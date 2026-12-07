"""/firstwright:migrate: remove an old hand-installed setup piece by piece, with a backup, and restore it.

    migrate.py plan [--json]
    migrate.py remove --backup NAME [--dry-run] [--json] ID [ID ...]
    migrate.py addendum --backup NAME [--dry-run] [--json]      (text on stdin)
    migrate.py restore NAME [--dry-run] [--json]

The skill asks the user about each piece; this script acts only on the ids it is given,
and only on ids `oldsetup.find()` reports right now (anything else refuses the whole call).
Each removed piece is first copied to `~/.config/firstwright/backups/NAME/pieces/<n>` and
recorded in `manifest.json` (original path, kind, action, mode, symlink target, sha256
before and after); only then is its removal applied. Several calls may share one NAME.

`addendum` appends the given text to the user policy addendum, backed up the same way.
`restore` puts back every entry, newest first, after checking all of them (all or nothing):
whole files, folders and links only where the destination is absent or already identical;
edited files get their original bytes when unchanged since migrate, otherwise only the
dropped keys, hooks or lines are re-inserted when none of them is present again.
`--dry-run` reports everything and changes nothing. Exit codes: 0 done, 1 refused, 2 usage.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import fwlib
import oldsetup

MANIFEST = "manifest.json"
ADDENDUM_ID = "addendum"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
EDITS = ("drop_lines", "drop_json_keys", "drop_hook_commands")


class MigrateError(Exception):
    pass


# --- paths, hashes, writes ---------------------------------------------------


def backup_dir(name):
    if not _NAME.fullmatch(name) or ".." in name:
        raise MigrateError(f"bad backup name {name!r}; use letters, digits, '.', '_' and '-'")
    return fwlib.user_config_dir() / "backups" / name


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    """sha256 of what is at path (file bytes, link target, or a folder's whole tree); None if absent."""
    path = Path(path)
    if not os.path.lexists(path):
        return None
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode):
        return _sha(b"link:" + os.fsencode(os.readlink(path)))
    if stat.S_ISREG(st.st_mode):
        return _sha(path.read_bytes())
    if not stat.S_ISDIR(st.st_mode):
        return _sha(b"other")
    h = hashlib.sha256(b"tree")
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames.sort()
        for name in sorted(dirnames + filenames):
            p = Path(dirpath) / name
            mode = p.lstat().st_mode
            h.update(f"\0{p.relative_to(path).as_posix()}\0{stat.S_IFMT(mode):o}\0{stat.S_IMODE(mode):o}\0".encode())
            if not stat.S_ISDIR(mode):
                h.update(digest(p).encode())
    return h.hexdigest()


def _mode(path):
    return stat.S_IMODE(Path(path).lstat().st_mode)


def write_bytes(path, data, mode):
    """Atomically replace path with data and set its mode."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _launchctl():
    exe = shutil.which("launchctl")
    if not exe:
        raise MigrateError("`launchctl` was not found on PATH; the launchd job cannot be handled here")
    return exe


def _run_launchctl(verb, path):
    proc = subprocess.run([_launchctl(), verb, str(path)], capture_output=True, text=True, check=False)
    if proc.returncode:
        return f"launchctl {verb} {path} exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}"
    return None


# --- edits (pure, on text) ---------------------------------------------------


def _json_style(text):
    found = re.search(r"[{\[][ \t]*\r?\n([ \t]+)\S", text)
    return (found.group(1) if found else None), text.endswith("\n")


def _dump(data, style):
    indent, newline = style
    return json.dumps(data, indent=indent, ensure_ascii=False) + ("\n" if newline else "")


def _parent(data, key, create=False):
    node = data
    for part in key[:-1]:
        if not isinstance(node, dict):
            return None
        if part not in node and create:
            node[part] = {}
        node = node.get(part)
    return node if isinstance(node, dict) else None


def drop_keys(data, keys):
    dropped = []
    for key in keys:
        parent = _parent(data, key)
        if parent is not None and key[-1] in parent:
            dropped.append({"key": list(key), "index": list(parent).index(key[-1]), "value": parent.pop(key[-1])})
    return dropped


def insert_keys(data, dropped):
    for item in reversed(dropped):
        parent = _parent(data, item["key"], create=True)
        name = item["key"][-1]
        if parent is None:
            raise MigrateError(f"cannot re-insert {'.'.join(item['key'])}: its parent is not an object")
        if name in parent:
            raise MigrateError(f"key {'.'.join(item['key'])} is present again; restore it by hand")
        pairs = list(parent.items())
        pairs.insert(min(item["index"], len(pairs)), (name, item["value"]))
        parent.clear()
        parent.update(pairs)


def drop_hooks(data, commands):
    hooks, dropped = data.get("hooks"), []
    if not isinstance(hooks, dict):
        return dropped
    for event_index, event in enumerate(list(hooks)):
        entries, kept_entries = hooks[event], []
        if not isinstance(entries, list):
            continue
        for entry_index, entry in enumerate(entries):
            inner = entry.get("hooks") if isinstance(entry, dict) else None
            if not isinstance(inner, list):
                kept_entries.append(entry)
                continue
            gone = [h for h in inner if isinstance(h, dict) and h.get("command") in commands]
            if not gone:
                kept_entries.append(entry)
                continue
            dropped.append({"event": event, "event_index": event_index, "entry_index": entry_index,
                            "entry": {**entry, "hooks": gone}})
            kept = [h for h in inner if h not in gone]
            if kept:
                kept_entries.append({**entry, "hooks": kept})
        if kept_entries:
            hooks[event] = kept_entries
        else:
            del hooks[event]
    return dropped


def insert_hooks(data, dropped):
    present = set(oldsetup_commands(data))
    for item in dropped:
        for hook in item["entry"]["hooks"]:
            if hook.get("command") in present:
                raise MigrateError(f"hook command {hook['command']!r} is present again; restore it by hand")
    if not isinstance(data.setdefault("hooks", {}), dict):
        raise MigrateError("cannot re-insert hooks: `hooks` is not an object")
    hooks = data["hooks"]
    for item in reversed(dropped):
        if item["event"] not in hooks:
            pairs = list(hooks.items())
            pairs.insert(min(item["event_index"], len(pairs)), (item["event"], []))
            hooks.clear()
            hooks.update(pairs)
        entries = hooks[item["event"]]
        if not isinstance(entries, list):
            raise MigrateError(f"cannot re-insert hooks: `hooks.{item['event']}` is not a list")
        entries.insert(min(item["entry_index"], len(entries)), item["entry"])


def oldsetup_commands(data):
    hooks = data.get("hooks") if isinstance(data, dict) else None
    for entries in hooks.values() if isinstance(hooks, dict) else []:
        for entry in entries if isinstance(entries, list) else []:
            for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
                if isinstance(hook, dict):
                    yield hook.get("command")


def drop_lines(text, lines, indexes):
    """Drop each line at its recorded index, only where that index still holds that exact line."""
    if len(indexes) != len(lines) or len(set(indexes)) != len(lines):
        raise MigrateError("the lines to drop do not match their positions")
    all_lines, want = text.splitlines(keepends=True), dict(zip(indexes, lines, strict=True))
    for index, bare in want.items():
        if not 0 <= index < len(all_lines) or all_lines[index].splitlines()[0] != bare:
            raise MigrateError(f"line {index + 1} is no longer {bare!r}; nothing was changed")
    kept = [line for index, line in enumerate(all_lines) if index not in want]
    return "".join(kept), [[index, all_lines[index]] for index in sorted(want)]


def insert_lines(text, dropped):
    lines = text.splitlines(keepends=True)
    bare = {line.rstrip("\r\n") for line in lines}
    for _, line in dropped:
        if line.rstrip("\r\n") in bare:
            raise MigrateError(f"line {line.rstrip()!r} is present again; restore it by hand")
    for index, line in dropped:
        if lines and not lines[-1].endswith("\n") and index >= len(lines):
            lines[-1] += "\n"
        lines.insert(min(index, len(lines)), line)
    return "".join(lines)


def _edit(action, remove, before):
    """(new bytes, dropped) for an edit action applied to `before`."""
    text = _decode(before, remove["path"])
    if action == "drop_lines":
        new, dropped = drop_lines(text, remove["lines"], remove["indexes"])
        return new.encode("utf-8"), dropped
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise MigrateError(f"{remove['path']} is not valid JSON: {exc}") from exc
    if action == "drop_json_keys":
        dropped = drop_keys(data, remove["keys"])
    else:
        dropped = drop_hooks(data, remove["commands"])
    return _dump(data, _json_style(text)).encode("utf-8"), dropped


def _decode(data, path):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MigrateError(f"{path} is not UTF-8 text ({exc}); fix or restore it by hand") from exc


def _reinsert(action, current, dropped):
    text = _decode(current, "it")
    if action == "drop_lines":
        return insert_lines(text, dropped).encode("utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise MigrateError(f"is not valid JSON now ({exc}); restore it by hand") from exc
    (insert_keys if action == "drop_json_keys" else insert_hooks)(data, dropped)
    return _dump(data, _json_style(text)).encode("utf-8")


# --- manifest ---------------------------------------------------------------


def load_manifest(bdir):
    path = bdir / MANIFEST
    if not path.exists():
        return {"version": 1, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "entries": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise MigrateError(f"the backup manifest {path} is not readable JSON ({exc}); nothing was changed") from exc
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise MigrateError(f"the backup manifest {path} has no valid `entries` list; nothing was changed")
    return data


def slot_for(piece_id):
    """Backup slot of a piece: named by its id, so a failed call never shifts later slots."""
    return "pieces/" + piece_id.replace(":", "_")


def _clear(path):
    """Remove a stale backup slot no manifest entry lists (left by a call that failed midway)."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def save_manifest(bdir, manifest):
    fwlib.write_atomic(bdir / MANIFEST, json.dumps(manifest, indent=2) + "\n")


# --- remove -----------------------------------------------------------------


def plan_remove(ids, bdir):
    """[(entry, before bytes or None, new bytes or None)] for every id, or MigrateError."""
    found = {p["id"]: p for p in oldsetup.find()}
    missing = [i for i in ids if i not in found]
    if missing:
        raise MigrateError(f"not found now, so not removed: {', '.join(missing)}; nothing was changed")
    manifest = load_manifest(bdir)
    done = {e.get("id") for e in manifest["entries"]} & set(ids)
    if done:
        raise MigrateError(f"already in backup {bdir.name}: {', '.join(sorted(done))}; use a new backup name")
    virtual, steps = {}, []
    for piece in (p for p in found.values() if p["id"] in ids):
        remove = piece["remove"]
        action, path = remove["action"], Path(remove["path"])
        entry = {"id": piece["id"], "label": piece["label"], "path": str(path), "action": action,
                 "remove": remove, "backup": slot_for(piece["id"]), "mode": _mode(path), "link_target": None,
                 "sha256_before": digest(path), "sha256_after": None}
        before = new = None
        if action == "launchd_unload_then_delete":
            _launchctl()
            entry["kind"] = "launchd"
        elif action == "delete_file":
            entry["kind"] = "file"
        elif action == "delete_tree":
            entry["kind"] = "dir"
        elif action == "unlink":
            entry.update(kind="symlink", link_target=os.readlink(path))
        elif action in EDITS:
            real = Path(os.path.realpath(path))
            before = virtual[real] if real in virtual else real.read_bytes()
            new, dropped = _edit(action, remove, before)
            virtual[real] = new
            entry.update(kind="edit", edit_path=str(real), mode=_mode(real), dropped=dropped,
                         sha256_before=_sha(before), sha256_after=_sha(new))
        else:
            raise MigrateError(f"{piece['id']}: unknown removal action {action!r}")
        steps.append((entry, before, new))
    return manifest, steps


def apply_remove(bdir, manifest, steps):
    warnings = []
    for entry, before, new in steps:
        path, slot = Path(entry["path"]), bdir / entry["backup"]
        slot.parent.mkdir(parents=True, exist_ok=True)
        _clear(slot)
        if entry["kind"] == "edit":
            write_bytes(slot, before, 0o600)
        elif entry["kind"] in ("file", "launchd"):
            shutil.copy2(path, slot, follow_symlinks=False)
        elif entry["kind"] == "dir":
            shutil.copytree(path, slot, symlinks=True)
        if entry["kind"] != "symlink" and digest(slot) != entry["sha256_before"]:
            raise MigrateError(f"{entry['id']}: the backup copy does not match the original; stopped")
        manifest["entries"].append(entry)
        save_manifest(bdir, manifest)
        if entry["kind"] == "edit":
            write_bytes(entry["edit_path"], new, entry["mode"])
        elif entry["kind"] == "dir":
            shutil.rmtree(path)
        else:
            if entry["kind"] == "launchd":
                warning = _run_launchctl("unload", path)
                if warning:
                    warnings.append(warning)
            os.unlink(path)
    return warnings


# --- addendum ---------------------------------------------------------------


def plan_addendum(text, bdir):
    if not text.strip():
        raise MigrateError("no addendum text on stdin; nothing was written")
    path = addendum_path()
    real = Path(os.path.realpath(path))  # a symlinked policy.md is written through, so the link stays
    manifest = load_manifest(bdir)
    before = real.read_bytes() if real.exists() else None
    block = text if text.endswith("\n") else text + "\n"
    if before and not before.endswith(b"\n"):
        block = "\n" + block
    new = (before or b"") + block.encode("utf-8")
    entry = {"id": ADDENDUM_ID, "label": "user policy addendum", "path": str(path), "edit_path": str(real),
             "action": "append_text", "kind": "append", "backup": f"pieces/addendum-{len(manifest['entries'])}",
             "mode": _mode(real) if before is not None else 0o644, "link_target": None,
             "existed": before is not None, "appended": block,
             "sha256_before": _sha(before) if before is not None else None, "sha256_after": _sha(new)}
    return manifest, entry, before, new


def apply_addendum(bdir, manifest, entry, before, new):
    if before is not None:
        write_bytes(bdir / entry["backup"], before, 0o600)
    manifest["entries"].append(entry)
    save_manifest(bdir, manifest)
    write_bytes(entry["edit_path"], new, entry["mode"])


def addendum_path():
    return fwlib.user_config_dir() / "policy.md"


# --- restore ----------------------------------------------------------------

KINDS = {"delete_file": "file", "delete_tree": "dir", "unlink": "symlink", "launchd_unload_then_delete": "launchd",
         **dict.fromkeys(EDITS, "edit")}
_ADDENDUM_SLOT = re.compile(r"pieces/addendum-\d+")


def _untrusted(entry):
    """Why a manifest entry is not one migrate could have written for this HOME, else None.

    Restore writes only where a known piece (or the addendum) lives, so an edited or foreign
    manifest cannot point it anywhere else.
    """
    if entry.get("id") == ADDENDUM_ID:
        path = addendum_path()
        want = {"path": str(path), "edit_path": str(Path(os.path.realpath(path))), "action": "append_text",
                "kind": "append"}
        slot_ok = isinstance(entry.get("backup"), str) and _ADDENDUM_SLOT.fullmatch(entry["backup"])
    else:
        known = oldsetup.resolve(entry.get("id"))
        if not known:
            return f"unknown piece id {entry.get('id')!r} in the manifest"
        path, action = known
        want = {"path": str(path), "action": action, "kind": KINDS[action],
                "edit_path": str(Path(os.path.realpath(path))) if KINDS[action] == "edit" else None}
        slot_ok = entry.get("backup") == slot_for(entry["id"])
    for key in ("path", "edit_path"):
        if entry.get(key) != want[key]:
            return f"manifest {key} {entry.get(key)!r} is not where this piece lives ({want[key]})"
    if (entry.get("action"), entry.get("kind")) != (want["action"], want["kind"]):
        return f"manifest action {entry.get('action')!r} does not fit this piece"
    if not slot_ok:
        return f"bad backup slot {entry.get('backup')!r} in the manifest"
    if not isinstance(entry.get("mode"), int) or not 0 <= entry["mode"] <= 0o7777:
        return "bad file mode in the manifest"
    return None


def _restore_step(entry, bdir, virtual, origins):
    """One restore op for entry: (op, data). Raises MigrateError to refuse.

    `origins` maps each edited file to its sha256 before its first recorded edit, so a file
    already back at that state counts as in place for every later edit too.
    """
    path, slot, kind = Path(entry["path"]), bdir / entry["backup"], entry["kind"]
    if kind in ("file", "dir", "symlink", "launchd"):
        current = digest(path)
        if current == entry["sha256_before"]:
            return "skip", None
        if current is not None:
            raise MigrateError(f"{path} exists and differs from the backup; move it away first")
        if kind != "symlink" and digest(slot) != entry["sha256_before"]:
            raise MigrateError(f"the backup copy {slot} is missing or changed")
        if kind == "launchd":
            _launchctl()
        return kind, None
    real = Path(entry["edit_path"])
    current = virtual[real] if real in virtual else (real.read_bytes() if real.exists() else None)
    if kind == "append" and not entry["existed"]:
        if current is None:
            return "skip", None
        if _sha(current) == entry["sha256_after"]:
            virtual[real] = None
            return "delete", None
    if current is None:
        raise MigrateError(f"{real} is missing; restore it by hand from {slot}")
    sha = _sha(current)
    if sha in (entry["sha256_before"], origins.get(real)):
        return "skip", None
    if sha == entry["sha256_after"]:
        original = slot.read_bytes()
        if _sha(original) != entry["sha256_before"]:
            raise MigrateError(f"the backup copy {slot} is changed")
        virtual[real] = original
        return "write", (original, entry["mode"])
    if kind == "append":
        block = entry["appended"].encode("utf-8")
        if current.count(block) != 1:
            raise MigrateError(f"{real} changed since migrate and the added text is not there once; edit it by hand")
        new = current.replace(block, b"", 1)
    else:
        try:
            new = _reinsert(entry["action"], current, entry["dropped"])
        except MigrateError as exc:
            raise MigrateError(f"{real} changed since migrate: {exc}") from exc
    virtual[real] = new
    return "write", (new, _mode(real))


def plan_restore(bdir):
    if not (bdir / MANIFEST).exists():
        raise MigrateError(f"no backup named {bdir.name} (looked for {bdir / MANIFEST})")
    entries = load_manifest(bdir)["entries"]
    errors = [f"{e.get('id')}: {why}" for e in entries if (why := _untrusted(e))]
    if errors:
        raise MigrateError("restore refused, nothing was changed:\n  " + "\n  ".join(errors))
    virtual, steps, origins = {}, [], {}
    for entry in entries:
        if entry["kind"] in ("edit", "append") and entry.get("sha256_before"):
            origins.setdefault(Path(entry["edit_path"]), entry["sha256_before"])
    for entry in reversed(entries):
        try:
            steps.append((entry, *_restore_step(entry, bdir, virtual, origins)))
        except MigrateError as exc:
            errors.append(f"{entry['id']}: {exc}")
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
            errors.append(f"{entry['id']}: the manifest entry is malformed ({exc!r})")
    if errors:
        raise MigrateError("restore refused, nothing was changed:\n  " + "\n  ".join(errors))
    return steps


def apply_restore(bdir, steps):
    warnings = []
    for entry, op, data in steps:
        path, slot = Path(entry["path"]), bdir / entry["backup"]
        if op in ("file", "launchd", "dir", "symlink"):
            path.parent.mkdir(parents=True, exist_ok=True)
        if op in ("file", "launchd"):
            shutil.copy2(slot, path, follow_symlinks=False)
            os.chmod(path, entry["mode"])
            if op == "launchd":
                warning = _run_launchctl("load", path)
                if warning:
                    warnings.append(warning)
        elif op == "dir":
            shutil.copytree(slot, path, symlinks=True)
            os.chmod(path, entry["mode"])
        elif op == "symlink":
            os.symlink(entry["link_target"], path)
        elif op == "write":
            write_bytes(entry["edit_path"], *data)
        elif op == "delete":
            os.unlink(entry["edit_path"])
    return warnings


# --- CLI --------------------------------------------------------------------


def cmd_plan(args):
    pieces = oldsetup.find()
    policy = next((Path(p["path"]) / "POLICY.md" for p in pieces if p["id"] == "orchestration-policy"), None)
    result = {"ok": True, "backup_name": time.strftime("%Y%m%d-%H%M%S"), "pieces": pieces,
              "old_policy": str(policy) if policy and policy.is_file() else None}
    if args.json:
        return result
    if not pieces:
        print("No hand-installed setup found; nothing to migrate.")
    for p in pieces:
        print(f"- {p['id']}: {p['label']}\n    {p['path']}\n    removal: {p['removal']}")
    if result["old_policy"]:
        print(f"Old policy file: {result['old_policy']}")
    print(f"Suggested backup name: {result['backup_name']}")
    return result


def cmd_remove(args):
    bdir = backup_dir(args.backup)
    manifest, steps = plan_remove(args.ids, bdir)
    warnings = [] if args.dry_run else apply_remove(bdir, manifest, steps)
    verb = "Would remove" if args.dry_run else "Removed"
    lines = [f"{verb} {e['id']} ({e['action']}): {e['path']}" for e, _, _ in steps]
    return {"ok": True, "dry_run": args.dry_run, "backup": str(bdir), "lines": lines, "warnings": warnings,
            "removed": [e["id"] for e, _, _ in steps]}


def cmd_addendum(args):
    bdir = backup_dir(args.backup)
    manifest, entry, before, new = plan_addendum(sys.stdin.read(), bdir)
    if not args.dry_run:
        apply_addendum(bdir, manifest, entry, before, new)
    verb = "Would append" if args.dry_run else "Appended"
    return {"ok": True, "dry_run": args.dry_run, "backup": str(bdir), "warnings": [],
            "lines": [f"{verb} {len(entry['appended'].strip().splitlines())} line(s) to {entry['path']}"]}


def cmd_restore(args):
    bdir = backup_dir(args.name)
    steps = plan_restore(bdir)
    warnings = [] if args.dry_run else apply_restore(bdir, steps)
    verb = "Would restore" if args.dry_run else "Restored"
    lines = [f"{'Already in place' if op == 'skip' else verb} {e['id']}: {e['path']}" for e, op, _ in steps]
    return {"ok": True, "dry_run": args.dry_run, "backup": str(bdir), "lines": lines, "warnings": warnings}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="migrate.py", description="Remove or restore an old hand-installed setup.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="list the pieces found and what removal does")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("remove", help="back up and remove the given pieces")
    p.add_argument("--backup", required=True, help="backup folder name, shared by calls of one migration")
    p.add_argument("ids", nargs="+")
    p = sub.add_parser("addendum", help="append stdin text to the user policy addendum")
    p.add_argument("--backup", required=True)
    p = sub.add_parser("restore", help="put back every piece in a backup")
    p.add_argument("name")
    for name, p in sub.choices.items():
        if name != "plan":
            p.add_argument("--dry-run", action="store_true", help="report everything, change nothing")
            p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    handler = {"plan": cmd_plan, "remove": cmd_remove, "addendum": cmd_addendum, "restore": cmd_restore}
    try:
        result = handler[args.command](args)
    except (MigrateError, OSError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}))
        print(f"migrate {args.command} failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
    elif args.command != "plan":
        for line in result["lines"] + [f"warning: {w}" for w in result["warnings"]]:
            print(line)
        if args.command != "restore" and not args.dry_run:
            print(f"Backup: {result['backup']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
