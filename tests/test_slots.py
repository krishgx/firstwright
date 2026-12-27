"""Skill slots: the SubagentStart hook, slot resolution and the skills command."""

import json
import os
import time

import pytest

from conftest import SCRIPTS_DIR

DESIGNER = "firstwright:ui-designer"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def listing(names, initial=True, sidechain=False, **extra):
    attachment = {"type": "skill_listing", "names": names, "isInitial": initial, **extra}
    return {"type": "attachment", "isSidechain": sidechain, "attachment": attachment}


@pytest.fixture
def transcript(tmp_path):
    def make(*records):
        path = tmp_path / "session.jsonl"
        lines = [{"type": "user", "message": {"content": "hi"}}, *records]
        path.write_text("\n".join(json.dumps(r) for r in lines) + "\n")
        return str(path)

    return make


@pytest.fixture
def start(run_script):
    def run(agent=DESIGNER, transcript_path=None, **kwargs):
        payload = {
            "session_id": "s1",
            "hook_event_name": "SubagentStart",
            "agent_id": "a1",
            "agent_type": agent,
        }
        if transcript_path:
            payload["transcript_path"] = transcript_path
        result = run_script("slots.py", payload, **kwargs)
        assert result.code == 0, result.stderr
        if not result.stdout.strip():
            return None
        out = result.json["hookSpecificOutput"]
        assert out["hookEventName"] == "SubagentStart"
        return out["additionalContext"]

    return run


def choose(folder, role, slot, skill, extras=None):
    path = folder / "skills.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    entry = {"skill": skill}
    if extras is not None:
        entry["extras"] = extras
    data.setdefault(role, {})[slot] = entry
    write_json(path, data)


# --- SubagentStart hook ------------------------------------------------------


def test_silent_for_main_session_and_foreign_agents(run_script, sandbox):
    (sandbox.user_config / "roles").mkdir(parents=True)
    (sandbox.user_config / "roles" / "ui-designer.md").write_text("Be bold.")
    main = run_script("slots.py", {"session_id": "s1", "hook_event_name": "SubagentStart"})
    other = run_script("slots.py", {"hook_event_name": "SubagentStart", "agent_type": "impeccable:ui-designer"})
    unknown = run_script("slots.py", {"hook_event_name": "SubagentStart", "agent_type": "firstwright:nobody"})
    for result in (main, other, unknown):
        assert result.code == 0 and result.stdout == ""


def test_malformed_input_is_silent(run_script):
    result = run_script("slots.py", stdin="not json")
    assert result.code == 0 and result.stdout == ""


def test_default_slot_named_when_installed(start, transcript):
    text = start(transcript_path=transcript(listing(["impeccable:impeccable", "grill"])))
    assert "`impeccable:impeccable`" in text
    assert "warning" not in text.lower()


def test_default_missing_falls_back_to_builtin_silently(start, transcript):
    text = start(transcript_path=transcript(listing(["grill"])))
    assert "impeccable" not in text
    assert "design: no skill; follow the guidance in your own agent file." in text
    assert "not installed" not in text


def test_project_choice_of_installed_skill_is_named(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "acme:design")
    text = start(transcript_path=transcript(listing(["acme:design", "impeccable:impeccable"])))
    assert "`acme:design`" in text
    assert "impeccable" not in text


def test_missing_choice_falls_back_to_default_with_one_line_warning(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "acme:gone")
    text = start(transcript_path=transcript(listing(["impeccable:impeccable"])))
    assert "load the `impeccable:impeccable` skill first" in text
    warnings = [line for line in text.splitlines() if "acme:gone" in line]
    assert len(warnings) == 1
    assert "project" in warnings[0] and "not installed" in warnings[0]


def test_missing_choice_and_missing_default_use_fallback(start, transcript, sandbox):
    choose(sandbox.user_config, "ui-designer", "design", "acme:gone")
    text = start(transcript_path=transcript(listing(["grill"])))
    assert "design: no skill" in text
    assert "acme:gone" in text and "user" in text


def test_project_wins_over_user_per_slot(start, transcript, sandbox):
    choose(sandbox.user_config, "fullstack-developer", "test-first", "user-tdd")
    choose(sandbox.user_config, "fullstack-developer", "motion", "user-motion")
    choose(sandbox.project_config, "fullstack-developer", "test-first", "project-tdd")
    path = transcript(listing(["user-tdd", "project-tdd", "user-motion"]))
    text = start("firstwright:fullstack-developer", transcript_path=path)
    assert "`project-tdd`" in text and "user-tdd" not in text
    assert "`user-motion`" in text


def test_extras_listed_and_missing_extras_warned(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "impeccable:impeccable", ["animate", "gone"])
    text = start(transcript_path=transcript(listing(["impeccable:impeccable", "animate"])))
    assert "Also load: `animate`." in text
    assert any("'gone'" in line and "skipping" in line for line in text.splitlines())


def test_builtin_choice_is_honoured(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "builtin")
    text = start(transcript_path=transcript(listing(["impeccable:impeccable"])))
    assert "design: no skill" in text and "warning" not in text.lower()


def test_addenda_user_then_project(start, sandbox, transcript):
    for folder, text in ((sandbox.user_config, "USER RULE"), (sandbox.project_config, "PROJECT RULE")):
        (folder / "roles").mkdir(parents=True)
        (folder / "roles" / "ui-designer.md").write_text(text + "\n")
    text = start(transcript_path=transcript(listing(["impeccable:impeccable"])))
    assert text.index("slots") < text.index("USER RULE") < text.index("PROJECT RULE")
    assert "User addendum for ui-designer" in text and "Project addendum for ui-designer" in text


def test_role_without_slots_gets_only_addenda(start, sandbox):
    assert start("firstwright:surgeon-reviewer") is None
    (sandbox.project_config / "roles").mkdir(parents=True)
    (sandbox.project_config / "roles" / "surgeon-reviewer.md").write_text("Check migrations.")
    text = start("firstwright:surgeon-reviewer")
    assert text == "Project addendum for surgeon-reviewer:\nCheck migrations."


def test_subagent_start_injects_project_memory_taste_and_role_addenda(start, sandbox):
    sandbox.user_config.mkdir(parents=True)
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "project.md").write_text("Acme app: never violate request-policy.md.")
    (sandbox.user_config / "taste.md").write_text("User taste note.")
    (sandbox.project_config / "taste.md").write_text("Project taste note.")
    (sandbox.project_config / "roles").mkdir(parents=True)
    (sandbox.project_config / "roles" / "surgeon-reviewer.md").write_text("Check migrations.")

    text = start("firstwright:surgeon-reviewer")
    assert "Acme app: never violate request-policy.md." in text
    assert "User taste note." in text
    assert "Project taste note." in text
    assert "Project addendum for surgeon-reviewer:\nCheck migrations." in text
    assert text.index("Acme app") < text.index("User taste note") < text.index("Project taste note") < text.index("Check migrations")


def test_subagent_start_warns_when_project_memory_exceeds_cap(start, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "project.md").write_text("m" * 2_100)
    text = start("firstwright:surgeon-reviewer")
    assert "2,000-char cap" in text
    assert ("m" * 100) not in text


# --- transcript folding ------------------------------------------------------


def test_listings_fold_in_order(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "late:skill")
    path = transcript(
        listing(["impeccable:impeccable"]),
        listing(["late:skill"], initial=False),
        {"type": "assistant", "message": {"model": "claude-haiku-5-5"}},
        listing(["subagent:only"], initial=False, sidechain=True),
    )
    assert "`late:skill`" in start(transcript_path=path)


def test_new_initial_listing_replaces_and_removals_apply(start, transcript, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "old:skill")
    path = transcript(
        listing(["old:skill", "impeccable:impeccable"]),
        listing(["impeccable:impeccable"]),
    )
    assert "old:skill" in start(transcript_path=path).split("\n")[-1]  # warning line
    path = transcript(
        listing(["old:skill", "impeccable:impeccable"]),
        listing([], initial=False, removedNames=["old:skill"]),
    )
    assert "load the `impeccable:impeccable` skill first" in start(transcript_path=path)


def read_names(probe, path):
    body = (
        "import slotlib\n"
        f"names = slotlib.read_listing({str(path)!r})\n"
        "print(json.dumps(None if names is None else sorted(names)))\n"
    )
    return probe(body).json


def append(path, *records, newline=True):
    with open(path, "a") as handle:
        handle.write("\n".join(json.dumps(r) for r in records) + ("\n" if newline else ""))


def test_listing_cache_resumes_from_where_it_stopped(probe, sandbox, transcript):
    path = transcript(listing(["a:one"]))
    assert read_names(probe, path) == ["a:one"]
    caches = list((sandbox.data / "listing-cache").glob("*.json"))
    assert len(caches) == 1

    # A resumed read starts from the cached names, not from the top of the file.
    cache = json.loads(caches[0].read_text())
    cache["names"] = ["from:cache"]
    caches[0].write_text(json.dumps(cache))
    append(path, listing(["b:two"], initial=False))
    assert read_names(probe, path) == ["b:two", "from:cache"]
    append(path, listing([], initial=False, removedNames=["from:cache"]))
    assert read_names(probe, path) == ["b:two"]


def test_listing_cache_waits_for_a_complete_last_line(probe, transcript):
    path = transcript(listing(["a:one"]))
    assert read_names(probe, path) == ["a:one"]
    line = json.dumps(listing(["b:two"], initial=False))
    with open(path, "a") as handle:
        handle.write(line[:20])  # Claude Code is mid-write
    assert read_names(probe, path) == ["a:one"]
    with open(path, "a") as handle:
        handle.write(line[20:] + "\n")
    assert read_names(probe, path) == ["a:one", "b:two"]
    append(path, listing(["c:three"], initial=False), newline=False)
    assert read_names(probe, path) == ["a:one", "b:two", "c:three"]


def test_listing_cache_rereads_a_rewritten_transcript(probe, transcript):
    path = transcript(listing(["a:one"]), listing(["b:two"], initial=False))
    assert read_names(probe, path) == ["a:one", "b:two"]
    path = transcript(listing(["c:new"]), listing(["d:new"], initial=False))
    assert read_names(probe, path) == ["c:new", "d:new"]
    path = transcript(listing(["e:short"]))
    assert read_names(probe, path) == ["e:short"]


def age(path, seconds):
    """Backdate a path; a symlink itself where the OS can (not Windows).

    Without lutime, aging a symlink ages its target instead; the test ages that
    target to the same stamp, so a prune that followed the link would still delete it.
    """
    stamp = time.time() - seconds
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, (stamp, stamp), follow_symlinks=False)
    else:
        os.utime(path, (stamp, stamp))


def test_listing_cache_prunes_old_entries_at_most_once_a_day(probe, sandbox, transcript, tmp_path):
    day = 24 * 3600
    cache = sandbox.data / "listing-cache"
    cache.mkdir()
    old, fresh = cache / "old.json", cache / "fresh.json"
    stale_tmp, live_tmp = cache / ".old.json.abc.tmp", cache / ".fresh.json.def.tmp"
    for path in (old, fresh, stale_tmp, live_tmp):
        path.write_text("{}")
    age(old, 31 * day)
    age(fresh, 29 * day)
    age(stale_tmp, 2 * 3600)
    age(live_tmp, 10 * 60)
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    age(outside, 60 * day)
    links = [cache / "link.json", cache / ".link.tmp"]
    for link in links:
        link.symlink_to(outside)
        age(link, 60 * day)
    sibling = sandbox.data / "sibling.json"
    sibling.write_text("{}")
    age(sibling, 60 * day)

    path = transcript(listing(["a:one"]))
    assert read_names(probe, path) == ["a:one"]
    assert not old.exists() and not stale_tmp.exists()
    assert fresh.exists() and live_tmp.exists()
    assert all(os.path.lexists(link) for link in links)
    assert outside.exists() and sibling.exists()

    # Within a day, a further cache write does not prune again.
    again = cache / "again.json"
    again.write_text("{}")
    age(again, 31 * day)
    append(path, listing(["b:two"], initial=False))
    assert read_names(probe, path) == ["a:one", "b:two"]
    assert again.exists()

    # Once the last prune is a day old, the next cache write prunes.
    for stamp in cache.iterdir():
        if not stamp.name.endswith((".json", ".tmp")):
            age(stamp, day + 60)
    append(path, listing(["c:three"], initial=False))
    assert read_names(probe, path) == ["a:one", "b:two", "c:three"]
    assert not again.exists()
    assert fresh.exists() and all(os.path.lexists(link) for link in links)


def test_large_transcript_resolves_fast(probe, transcript):
    path = transcript(listing(["a:one"]))
    filler = json.dumps({"type": "assistant", "message": {"content": "x" * 1000}}) + "\n"
    with open(path, "a") as handle:
        handle.write(filler * 50_000)  # about 50 MB
    append(path, listing(["b:two"], initial=False))
    body = (
        "import time, slotlib\n"
        f"path = {path!r}\n"
        "t0 = time.perf_counter(); cold = sorted(slotlib.read_listing(path))\n"
        "t1 = time.perf_counter()\n"
        f"open(path, 'a').write({json.dumps(listing(['c:three'], initial=False))!r} + '\\n')\n"
        "t2 = time.perf_counter(); warm = sorted(slotlib.read_listing(path))\n"
        "t3 = time.perf_counter()\n"
        "print(json.dumps([cold, warm, t1 - t0, t3 - t2]))\n"
    )
    cold, warm, cold_s, warm_s = probe(body).json
    assert cold == ["a:one", "b:two"]
    assert warm == ["a:one", "b:two", "c:three"]
    assert cold_s < 0.5, cold_s
    assert warm_s < 0.05, warm_s


# --- static sources (no listing yet) -----------------------------------------


def install_plugin(sandbox, name, skills, enabled=True):
    root = sandbox.home / "plugins-cache" / name
    for skill in skills:
        (root / "skills" / skill).mkdir(parents=True)
        (root / "skills" / skill / "SKILL.md").write_text(f"---\nname: {skill}\n---\n")
    claude = sandbox.home / ".claude"
    installed_path = claude / "plugins" / "installed_plugins.json"
    installed = json.loads(installed_path.read_text()) if installed_path.exists() else {"version": 2, "plugins": {}}
    installed["plugins"][f"{name}@market"] = [{"scope": "user", "installPath": str(root), "version": "1"}]
    write_json(installed_path, installed)
    settings_path = claude / "settings.json"
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {"enabledPlugins": {}}
    settings["enabledPlugins"][f"{name}@market"] = enabled
    write_json(settings_path, settings)


def test_static_sources_without_transcript(start, sandbox):
    install_plugin(sandbox, "impeccable", ["impeccable"])
    install_plugin(sandbox, "acme", ["other"])
    install_plugin(sandbox, "off", ["design"], enabled=False)
    (sandbox.home / ".claude" / "skills" / "my-design").mkdir(parents=True)
    (sandbox.home / ".claude" / "skills" / "my-design" / "SKILL.md").write_text("---\nname: my-design\n---\n")

    def designer_with(skill):
        choose(sandbox.project_config, "ui-designer", "design", skill)
        return start()

    # Known installed: kept.
    assert "`my-design`" in designer_with("my-design")
    # Unknown plugin (maybe --plugin-dir) or unknown unscoped skill: kept, no warning.
    assert "`ghost:design`" in designer_with("ghost:design")
    assert "`bundled-thing`" in designer_with("bundled-thing")
    # Positively missing: skill absent from an enabled plugin, or plugin disabled.
    for missing in ("acme:design", "off:design"):
        text = designer_with(missing)
        assert "load the `impeccable:impeccable` skill first" in text
        assert f"'{missing}'" in text and "not installed" in text


def test_static_firstwright_skills_come_from_the_plugin(start, sandbox):
    choose(sandbox.project_config, "fullstack-developer", "test-first", "firstwright:no-such-skill")
    text = start("firstwright:fullstack-developer")
    assert "firstwright:no-such-skill" in text and "not installed" in text


def test_warnings_api_skips_disabled_roles(probe, sandbox, transcript):
    choose(sandbox.project_config, "ui-designer", "design", "acme:gone")
    body = (
        "import slotlib\n"
        f"print(json.dumps(slotlib.warnings(slotlib.Installed({transcript(listing(['x']))!r}))))\n"
    )
    assert len(probe(body).json) == 1
    assert probe(body, options={"designer": "false"}).json == []


# --- skills command ----------------------------------------------------------


@pytest.fixture
def cmd(run_script, tmp_path):
    def run(*argv, **kwargs):
        script = tmp_path / "run_cmd.py"
        script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
            "import skills_cmd\n"
            f"sys.exit(skills_cmd.main({list(argv)!r}))\n"
        )
        return run_script(script, stdin="", **kwargs)

    return run


def test_list_shows_all_agents_and_sources(cmd, transcript):
    result = cmd("list", "--transcript", transcript(listing(["impeccable:impeccable", "acme:design-kit"])))
    assert result.code == 0, result.stderr
    out = result.stdout
    for role in ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer"):
        assert role in out
    assert "design: impeccable:impeccable (default)" in out
    assert "acme:design-kit" in out  # candidate matching the slot name
    assert "skill listing" in out


def test_list_finds_transcript_by_session_id(cmd, sandbox):
    path = sandbox.home / ".claude" / "projects" / "-proj" / "abc-123.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(listing(["acme:design-kit"])) + "\n")
    out = cmd("list", "--session", "abc-123").stdout
    assert "skill listing" in out and "acme:design-kit" in out
    assert "skill folders" in cmd("list", "--session", "${CLAUDE_SESSION_ID}").stdout


def test_set_at_user_and_project_scope_project_wins(cmd, sandbox, transcript):
    path = transcript(listing(["impeccable:impeccable", "acme:a", "acme:b"]))
    user = cmd("set", "ui-designer", "design", "acme:a", "--scope", "user", "--transcript", path)
    assert user.code == 0, user.stderr
    assert (sandbox.user_config / "firstwright.conf").read_text() == "[skills]\ndesign = acme:a\n"
    assert "design: acme:a (user)" in cmd("list", "--transcript", path).stdout

    project = cmd("set", "ui-designer", "design", "acme:b", "--scope", "project", "--extras", "x, y", "--transcript", path)
    assert project.code == 0, project.stderr
    conf = sandbox.project_config / "firstwright.conf"
    assert conf.read_text().endswith("[skills]\ndesign = acme:b, x, y\n")
    assert "Now in effect: ui-designer design = acme:b (project)" in project.stdout
    assert "design: acme:b (project)" in cmd("list", "--transcript", path).stdout

    reset = cmd("reset", "ui-designer", "design", "--scope", "project", "--transcript", path)
    assert reset.code == 0 and conf.read_text().endswith("[skills]\ndesign =\n")
    assert "design: acme:a (user)" in cmd("list", "--transcript", path).stdout


def test_set_keeps_other_entries(cmd, sandbox):
    choose(sandbox.user_config, "fullstack-developer", "motion", "animate")
    choose(sandbox.user_config, "ui-designer", "design", "acme:old", ["extra"])
    assert cmd("set", "ui-designer", "design", "acme:a", "--scope", "user").code == 0
    assert (sandbox.user_config / "firstwright.conf").read_text() == "[skills]\ndesign = acme:a, extra\n"
    data = json.loads((sandbox.user_config / "skills.json").read_text())
    assert data == {"fullstack-developer": {"motion": {"skill": "animate"}}}


def test_set_without_extras_keeps_the_ones_that_count_now(cmd, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "acme:a", ["x", "y"])
    assert cmd("set", "ui-designer", "design", "acme:b", "--scope", "project").code == 0
    conf = sandbox.project_config / "firstwright.conf"
    assert conf.read_text().endswith("[skills]\ndesign = acme:b, x, y\n")
    assert cmd("set", "ui-designer", "design", "acme:c", "--scope", "project", "--extras", "").code == 0
    assert cmd("set", "ui-designer", "design", "acme:d", "--scope", "project").code == 0
    assert conf.read_text().endswith("[skills]\ndesign = acme:d\n")


def test_reset_removes_a_choice_that_is_still_in_skills_json(cmd, sandbox):
    choose(sandbox.project_config, "ui-designer", "design", "acme:a")
    assert cmd("reset", "ui-designer", "design", "--scope", "project", "--json").json["changed"] is True
    assert list(sandbox.project_config.iterdir()) == []


@pytest.mark.parametrize(
    "argv, message",
    [
        (("set", "nobody", "design", "x", "--scope", "user"), "Unknown agent"),
        (("set", "ui-designer", "nope", "x", "--scope", "user"), "has no slot"),
        (("set", "surgeon-reviewer", "design", "x", "--scope", "project"), "has no slot"),
        (("set", "ui-designer", "design", "two words", "--scope", "user"), "one word"),
    ],
)
def test_set_validates(cmd, sandbox, argv, message):
    result = cmd(*argv)
    assert result.code != 0 and message in result.stderr
    assert not sandbox.user_config.exists()
    assert not sandbox.project_config.exists()


def test_set_warns_when_choice_is_missing(cmd, transcript):
    path = transcript(listing(["impeccable:impeccable"]))
    out = cmd("set", "ui-designer", "design", "acme:gone", "--scope", "project", "--transcript", path).stdout
    assert "= impeccable:impeccable (default; project choice 'acme:gone' is not installed)" in out
    assert "warning:" in out


# --- skills command --json (the panel's interface) ---------------------------


def slot_of(listed, role, slot):
    agent = next(a for a in listed["agents"] if a["role"] == role)
    return next(s for s in agent["slots"] if s["slot"] == slot)


def test_list_json_has_every_agent_slot_source_and_candidates(cmd, transcript, sandbox):
    result = cmd("list", "--json", "--transcript", transcript(listing(["impeccable:impeccable", "acme:design-kit"])))
    assert result.code == 0, result.stderr
    data = result.json
    assert data["ok"] is True
    assert data["installed_source"] == "transcript"
    assert data["files"] == {
        "user": str(sandbox.user_config / "firstwright.conf"),
        "project": str(sandbox.project_config / "firstwright.conf"),
    }
    roles = [a["role"] for a in data["agents"]]
    for role in ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer"):
        assert role in roles
    design = slot_of(data, "ui-designer", "design")
    assert design["skill"] == "impeccable:impeccable" and design["source"] == "default"
    assert "acme:design-kit" in design["candidates"] and design["candidates"][-1] == "builtin"
    assert next(a for a in data["agents"] if a["role"] == "surgeon-reviewer")["slots"] == []
    assert "all_installed" not in data
    assert "acme:design-kit" in cmd("list", "--json", "--all", "--transcript", transcript(listing(["acme:design-kit"]))).json["all_installed"]


def test_set_and_reset_json_change_what_list_shows(cmd, sandbox, transcript):
    path = transcript(listing(["impeccable:impeccable", "acme:a"]))
    result = cmd("set", "ui-designer", "design", "acme:a", "--scope", "project", "--json", "--transcript", path)
    assert result.code == 0, result.stderr
    assert result.json["ok"] is True and result.json["path"] == str(sandbox.project_config / "firstwright.conf")
    assert result.json["effective"]["skill"] == "acme:a" and result.json["effective"]["source"] == "project"
    after = slot_of(cmd("list", "--json", "--transcript", path).json, "ui-designer", "design")
    assert (after["skill"], after["source"]) == ("acme:a", "project")

    reset = cmd("reset", "ui-designer", "design", "--scope", "project", "--json", "--transcript", path)
    assert reset.code == 0 and reset.json["ok"] is True and reset.json["changed"] is True
    assert reset.json["effective"]["source"] == "default"
    again = cmd("reset", "ui-designer", "design", "--scope", "project", "--json", "--transcript", path)
    assert again.json["changed"] is False


@pytest.mark.parametrize(
    "argv, message",
    [
        (("set", "nobody", "design", "x", "--scope", "user", "--json"), "Unknown agent"),
        (("set", "ui-designer", "design", "two words", "--scope", "user", "--json"), "one word"),
        (("set", "ui-designer", "design", "x", "--scope", "nowhere", "--json"), "invalid choice"),
    ],
)
def test_json_errors_are_json(cmd, sandbox, argv, message):
    result = cmd(*argv)
    assert result.code != 0
    assert result.json["ok"] is False and message in result.json["errors"][0]
    assert not sandbox.user_config.exists()
