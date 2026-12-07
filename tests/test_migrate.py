"""/firstwright:migrate: back up, remove only confirmed pieces, addendum on request, restore (acceptance 7).

Every test runs the real script in a throwaway HOME with a fake `launchctl` on PATH.
"""

import json
import os
import stat
from pathlib import Path

import pytest

from conftest import SCRIPTS_DIR
from oldsetup_fixture import ALL_PIECE_IDS, USER_CLAUDE_MD_OWN, plant_old_setup

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the hand-installed setup only existed on macOS")

STAMP = "20261207-120000"
CLAUDE_MD_LINES = ["<!-- agentfw:policy import, managed by agentfw -->", "@~/.claude/orchestration/POLICY.md"]


@pytest.fixture
def old(sandbox, tmp_path, request):
    """A planted old setup, the env to run migrate in, and the launchctl call log."""
    custom = getattr(request, "param", False)
    config = sandbox.home / "claude-config" if custom else sandbox.home / ".claude"
    target = plant_old_setup(sandbox.home, config)
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    log = tmp_path / "launchctl.log"
    launchctl = fake_bin / "launchctl"
    launchctl.write_text('#!/bin/sh\necho "$@" >> "$FAKE_LAUNCHCTL_LOG"\n')
    launchctl.chmod(0o755)
    env = {"PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}", "FAKE_LAUNCHCTL_LOG": str(log)}
    if custom:
        env["CLAUDE_CONFIG_DIR"] = str(config)

    class Old:
        pass

    o = Old()
    o.home, o.config, o.target, o.env, o.log = sandbox.home, config, target, env, log
    o.backups = sandbox.user_config / "backups"
    o.calls = lambda: log.read_text().splitlines() if log.exists() else []
    return o


def migrate(run_script, tmp_path, old, *args, stdin=""):
    wrapper = tmp_path / "migrate_cli.py"
    wrapper.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(SCRIPTS_DIR / 'migrate.py')!r}] + {list(args)!r}\n"
        f"runpy.run_path({str(SCRIPTS_DIR / 'migrate.py')!r}, run_name='__main__')\n"
    )
    return run_script(wrapper, stdin=stdin, env=old.env)


def snapshot(root, skip=()):
    """Every path under root: (kind, mode, bytes) for files, (kind, mode) for folders, link targets."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if any(rel == s or rel.startswith(s + "/") for s in skip):
                continue
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("link", os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("dir", stat.S_IMODE(st.st_mode))
            else:
                out[rel] = ("file", stat.S_IMODE(st.st_mode), p.read_bytes())
    return out


def manifest(old):
    return json.loads((old.backups / STAMP / "manifest.json").read_text())


def test_plan_lists_every_piece_with_its_removal_and_changes_nothing(run_script, tmp_path, old):
    before = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "plan", "--json")
    assert result.code == 0, result.stderr
    plan = result.json
    assert [p["id"] for p in plan["pieces"]] == list(ALL_PIECE_IDS)
    assert all(p["removal"] and p["remove"]["action"] for p in plan["pieces"])
    assert plan["old_policy"] == str(old.config / "orchestration" / "POLICY.md")
    assert len(plan["backup_name"]) >= 15
    text = migrate(run_script, tmp_path, old, "plan").stdout
    assert "deletes the link only; its target is never touched" in text
    assert snapshot(old.home) == before


@pytest.mark.parametrize("old", [False, True], indirect=True)
def test_remove_touches_only_the_given_ids_and_backs_each_up(run_script, tmp_path, old):
    ids = ["agent:fullstack-developer", "guard-hook-settings", "panel-settings",
           "claude-md-policy-import", "skill-link:make-tickets", "guard-hook-folder", "launchd-job"]
    before = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ids)
    assert result.code == 0, result.stderr

    after = snapshot(old.home, skip=[".config"])
    gone = {k for k in before if k not in after}
    changed = {k for k in after if k in before and after[k] != before[k]}
    cfg = old.config.relative_to(old.home).as_posix()
    assert gone == {f"{cfg}/agents/fullstack-developer.md", f"{cfg}/skills/make-tickets",
                    f"{cfg}/hooks/agent-guards", f"{cfg}/hooks/agent-guards/guard.py",
                    f"{cfg}/hooks/agent-guards/test_guard.sh",
                    "Library/LaunchAgents/local.agentfw.cleanup.plist"}
    assert changed == {f"{cfg}/settings.json", f"{cfg}/CLAUDE.md"}
    assert set(after) - set(before) == set()
    assert old.target.joinpath("SKILL.md").read_text().startswith("---\nname: make-tickets")
    assert (old.config / "CLAUDE.md").read_text() == "\n" + USER_CLAUDE_MD_OWN
    assert (old.config / "settings.json").read_text() == (
        '{\n  "enabledPlugins": {\n    "impeccable@impeccable": true\n  },\n'
        '  "hooks": {\n    "Stop": [\n      {\n        "hooks": [\n          {\n'
        '            "type": "command",\n            "command": "mt hook stop"\n'
        '          }\n        ]\n      }\n    ]\n  },\n  "extraKnownMarketplaces": {}\n}\n')
    assert old.calls() == [f"unload {old.home}/Library/LaunchAgents/local.agentfw.cleanup.plist"]

    entries = manifest(old)["entries"]
    assert sorted(e["id"] for e in entries) == sorted(ids)
    for e in entries:
        assert {"path", "kind", "action", "mode", "link_target", "sha256_before", "sha256_after"} <= set(e)
        assert len(e["sha256_before"]) == 64
    by_id = {e["id"]: e for e in entries}
    assert by_id["skill-link:make-tickets"]["link_target"] == str(old.target)
    assert by_id["agent:fullstack-developer"]["sha256_after"] is None
    assert len(by_id["panel-settings"]["sha256_after"]) == 64


def test_refuses_ids_not_found_and_bad_backup_names(run_script, tmp_path, old):
    before = snapshot(old.home)
    for args in (["agent:my-helper", "agent:ui-designer"], ["no-such-piece"]):
        result = migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *args)
        assert result.code == 1 and "not found" in result.stderr
    result = migrate(run_script, tmp_path, old, "remove", "--backup", "../escape", "agent:ui-designer")
    assert result.code == 1 and "backup name" in result.stderr
    assert snapshot(old.home) == before


def test_dry_run_reports_and_changes_nothing(run_script, tmp_path, old):
    before = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "remove", "--dry-run", "--backup", STAMP, *ALL_PIECE_IDS)
    assert result.code == 0, result.stderr
    assert "Would remove" in result.stdout and "panel-settings" in result.stdout
    result = migrate(run_script, tmp_path, old, "addendum", "--dry-run", "--backup", STAMP, stdin="- note\n")
    assert result.code == 0 and "Would append" in result.stdout
    assert snapshot(old.home) == before and old.calls() == []

    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ALL_PIECE_IDS).code == 0
    removed = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "restore", STAMP, "--dry-run")
    assert result.code == 0, result.stderr
    assert "Would restore" in result.stdout
    assert snapshot(old.home) == removed and len(old.calls()) == 1


def test_addendum_is_written_only_on_the_explicit_step(run_script, tmp_path, old, sandbox):
    policy = sandbox.user_config / "policy.md"
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ALL_PIECE_IDS).code == 0
    assert not policy.exists()
    result = migrate(run_script, tmp_path, old, "addendum", "--backup", STAMP, stdin="")
    assert result.code == 1 and not policy.exists()

    policy.write_text("- my rule")
    result = migrate(run_script, tmp_path, old, "addendum", "--backup", STAMP, stdin="- leftover line\n")
    assert result.code == 0, result.stderr
    assert policy.read_text() == "- my rule\n- leftover line\n"
    entry = manifest(old)["entries"][-1]
    assert entry["id"] == "addendum" and entry["path"] == str(policy)


@pytest.mark.parametrize("old", [False, True], indirect=True)
def test_migrate_all_then_restore_is_byte_identical(run_script, tmp_path, old, sandbox):
    before = snapshot(old.home)
    half = len(ALL_PIECE_IDS) // 2
    assert migrate(run_script, tmp_path, old, "addendum", "--backup", STAMP, stdin="- x\n").code == 0
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ALL_PIECE_IDS[half:]).code == 0
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ALL_PIECE_IDS[:half]).code == 0
    assert migrate(run_script, tmp_path, old, "plan", "--json").json["pieces"] == []

    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 0, result.stderr
    assert snapshot(old.home, skip=[".config"]) == before
    assert not (sandbox.user_config / "policy.md").exists()
    plist = old.home / "Library" / "LaunchAgents" / "local.agentfw.cleanup.plist"
    assert old.calls() == [f"unload {plist}", f"load {plist}"]
    # A second restore finds everything in place and changes nothing.
    assert migrate(run_script, tmp_path, old, "restore", STAMP).code == 0
    assert snapshot(old.home, skip=[".config"]) == before


def test_restore_re_inserts_dropped_keys_and_lines_into_files_changed_since(run_script, tmp_path, old):
    settings, claude_md = old.config / "settings.json", old.config / "CLAUDE.md"
    ids = ["panel-settings", "guard-hook-settings", "claude-md-policy-import"]
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ids).code == 0
    data = json.loads(settings.read_text())
    data["theme"] = "dark"
    settings.write_text(json.dumps(data, indent=2) + "\n")
    claude_md.write_text(claude_md.read_text() + "- new rule\n")

    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 0, result.stderr
    data = json.loads(settings.read_text())
    assert data["theme"] == "dark"
    assert data["enabledPlugins"] == {"impeccable@impeccable": True, "agentfw@krish-mods": True}
    assert list(data["extraKnownMarketplaces"]) == ["krish-mods"]
    assert [h["command"] for h in data["hooks"]["PreToolUse"][0]["hooks"]] == [
        f"python3 {old.config}/hooks/agent-guards/guard.py"]
    assert claude_md.read_text().splitlines() == [*CLAUDE_MD_LINES, "", *USER_CLAUDE_MD_OWN.splitlines(),
                                                  "- new rule"]


def test_restore_refuses_conflicts_and_changes_nothing(run_script, tmp_path, old):
    agent = old.config / "agents" / "fullstack-developer.md"
    settings = old.config / "settings.json"
    ids = ["agent:fullstack-developer", "panel-settings", "skill:grill"]
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ids).code == 0
    agent.write_text("my own agent\n")
    current = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 1 and "differs" in result.stderr
    assert snapshot(old.home) == current

    agent.unlink()
    data = json.loads(settings.read_text())
    data["enabledPlugins"]["agentfw@krish-mods"] = False
    data["theme"] = "dark"
    settings.write_text(json.dumps(data, indent=2) + "\n")
    current = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 1 and "agentfw@krish-mods" in result.stderr
    assert snapshot(old.home) == current


def test_marketplace_manifest_is_reported_only_when_it_lists_only_the_old_panel(run_script, tmp_path, old):
    def ids():
        return {p["id"] for p in migrate(run_script, tmp_path, old, "plan", "--json").json["pieces"]}

    market = old.config / "mods" / ".claude-plugin" / "marketplace.json"
    assert "panel-marketplace-manifest" in ids()
    data = json.loads(market.read_text())
    data["plugins"].append({"name": "other-mod", "source": "./other-mod"})
    market.write_text(json.dumps(data))
    assert "panel-marketplace-manifest" not in ids()


def test_marketplace_registrations_are_gated_like_the_manifest(run_script, tmp_path, old):
    market = old.config / "mods" / ".claude-plugin" / "marketplace.json"
    data = json.loads(market.read_text())
    data["plugins"].append({"name": "other-mod", "source": "./other-mod"})
    market.write_text(json.dumps(data))
    pieces = {p["id"]: p for p in migrate(run_script, tmp_path, old, "plan", "--json").json["pieces"]}
    assert "panel-known-marketplace" not in pieces
    assert pieces["panel-settings"]["remove"]["keys"] == [["enabledPlugins", "agentfw@krish-mods"]]
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "panel-settings").code == 0
    settings = json.loads((old.config / "settings.json").read_text())
    assert "agentfw@krish-mods" not in settings["enabledPlugins"]
    assert list(settings["extraKnownMarketplaces"]) == ["krish-mods"]


def test_registrations_go_after_the_old_manifest_was_removed_first(run_script, tmp_path, old):
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP,
                   "panel-marketplace-manifest").code == 0
    pieces = {p["id"]: p for p in migrate(run_script, tmp_path, old, "plan", "--json").json["pieces"]}
    assert ["extraKnownMarketplaces", "krish-mods"] in pieces["panel-settings"]["remove"]["keys"]
    assert "panel-known-marketplace" in pieces


def test_unclosed_policy_marker_never_takes_the_users_own_lines(run_script, tmp_path, old):
    claude_md = old.config / "CLAUDE.md"
    claude_md.write_text("<!-- agentfw:policy import\n@~/.claude/orchestration/POLICY.md\n## Mine\n- keep\n")
    piece = next(p for p in migrate(run_script, tmp_path, old, "plan", "--json").json["pieces"]
                 if p["id"] == "claude-md-policy-import")
    assert piece["remove"]["lines"] == ["<!-- agentfw:policy import", "@~/.claude/orchestration/POLICY.md"]
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "claude-md-policy-import").code == 0
    assert claude_md.read_text() == "## Mine\n- keep\n"


def test_drop_lines_matches_by_index_not_the_first_equal_line(run_script, tmp_path, old):
    claude_md = old.config / "CLAUDE.md"
    original = "-->\n## Mine\n<!-- agentfw:policy import\n-->\n@~/.claude/orchestration/POLICY.md\n"
    claude_md.write_text(original)
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "claude-md-policy-import").code == 0
    assert claude_md.read_text() == "-->\n## Mine\n"
    assert migrate(run_script, tmp_path, old, "restore", STAMP).code == 0
    assert claude_md.read_text() == original


def _forge(old, change):
    path = old.backups / STAMP / "manifest.json"
    data = json.loads(path.read_text())
    change(data["entries"])
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("change, words", [
    (lambda e: e[0].update(path="{home}/evil.md"), "path"),
    (lambda e: e[0].update(id="agent:nobody"), "unknown piece"),
    (lambda e: e[1].update(edit_path="{home}/other.json"), "path"),
    (lambda e: e[0].update(kind="dir", action="delete_tree"), "action"),
    (lambda e: e[0].update(backup="../../escape"), "backup slot"),
])
def test_restore_refuses_manifest_entries_migrate_could_not_have_written(run_script, tmp_path, old, change, words):
    ids = ["agent:fullstack-developer", "panel-settings"]
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, *ids).code == 0

    def forged(entries):
        change(entries)
        for e in entries:
            for key in ("path", "edit_path"):
                if isinstance(e.get(key), str):
                    e[key] = e[key].replace("{home}", str(old.home))
    _forge(old, forged)
    current = snapshot(old.home)
    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 1 and words in result.stderr and "Traceback" not in result.stderr
    assert snapshot(old.home) == current


@pytest.mark.parametrize("existed", [True, False])
def test_addendum_on_a_symlinked_policy_keeps_the_link(run_script, tmp_path, old, sandbox, existed):
    real = old.home / "dotfiles" / "policy.md"
    real.parent.mkdir()
    if existed:
        real.write_text("- mine\n")
    policy = sandbox.user_config / "policy.md"
    policy.parent.mkdir(parents=True, exist_ok=True)
    policy.symlink_to(real)
    assert migrate(run_script, tmp_path, old, "addendum", "--backup", STAMP, stdin="- extra\n").code == 0
    assert policy.is_symlink() and real.read_text() == ("- mine\n" if existed else "") + "- extra\n"
    assert migrate(run_script, tmp_path, old, "restore", STAMP).code == 0
    assert policy.is_symlink() and os.readlink(policy) == str(real)
    assert real.read_text() == "- mine\n" if existed else not real.exists()


def test_a_failed_remove_does_not_block_a_retry_under_the_same_name(run_script, tmp_path, old):
    locked = old.config / "hooks" / "agent-guards" / "locked"
    locked.mkdir()
    (locked / "x.txt").write_text("x\n")
    locked.chmod(0o300)
    try:
        result = migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "guard-hook-folder")
        assert result.code == 1
    finally:
        locked.chmod(0o755)
    assert (old.config / "hooks" / "agent-guards").is_dir()
    result = migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "guard-hook-folder")
    assert result.code == 0, result.stderr
    assert not (old.config / "hooks" / "agent-guards").exists()
    assert migrate(run_script, tmp_path, old, "restore", STAMP).code == 0
    assert (locked / "x.txt").read_text() == "x\n"


def test_corrupt_manifest_and_non_utf8_settings_refuse_cleanly(run_script, tmp_path, old):
    assert migrate(run_script, tmp_path, old, "remove", "--backup", STAMP, "panel-settings").code == 0
    settings = old.config / "settings.json"
    settings.write_bytes(b'{"theme": "\xff"}\n')
    result = migrate(run_script, tmp_path, old, "restore", STAMP)
    assert result.code == 1 and "UTF-8" in result.stderr and "Traceback" not in result.stderr

    (old.backups / STAMP / "manifest.json").write_text("{not json")
    for args in (["restore", STAMP], ["remove", "--backup", STAMP, "agent:ui-designer"]):
        result = migrate(run_script, tmp_path, old, *args)
        assert result.code == 1 and "manifest" in result.stderr and "Traceback" not in result.stderr
    assert (old.config / "agents" / "ui-designer.md").exists()
