"""Tests for universal Advisory tier (AGENTS.md, .agents/skills/, non-GitHub CI, doctor support line)."""

import importlib
import re
import shutil
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import sync_advisory


def test_agents_md_and_agents_skills_are_in_sync():
    diffs = sync_advisory.sync(check=True)
    assert diffs == [], f"Out of sync advisory files: {diffs}. Run `python3 scripts/sync_advisory.py`."


def test_agents_md_is_tool_neutral_and_within_budget():
    text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(text) <= 5_500, f"AGENTS.md is {len(text)} chars (budget <= 5,500)"
    assert "AskUserQuestion" not in text
    assert "firstwright:" not in text
    assert "/clear" not in text
    assert "numbered options" in text
    assert "Advisory" in text
    assert "npx skills add" in text


GUARD_CLAIM = "guard enforces role limits"


def _session_policy(monkeypatch, tmp_path, tool, module):
    """The policy that this tool's session hook gives, in a project without notes of its own."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.syspath_prepend(str(REPO_ROOT / "adapters" / tool))
    return importlib.import_module(module).build_session_context(str(tmp_path))


def _assert_names_no_script(text):
    assert not re.search(r"check_port|worktree_setup\.py|tracker adapter|mintask", text)
    assert "`127.0.0.1` and `::1`" in text
    assert "`.worktreeinclude`" in text and "`worktree_setup` command" in text


def test_the_policy_for_skills_only_claims_no_guard_and_no_script():
    text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert GUARD_CLAIM not in text
    assert "auto-load" not in text  # without hooks, nothing loads the project's notes
    assert "no runtime role guard" in text
    _assert_names_no_script(text)


@pytest.mark.parametrize(("tool", "module"), [("codex", "codex_hooks"), ("antigravity", "agy_hooks")])
def test_the_policy_for_a_tool_with_the_guard_says_so(monkeypatch, tmp_path, tool, module):
    text = _session_policy(monkeypatch, tmp_path, tool, module)
    assert GUARD_CLAIM in text
    assert "auto-load" in text
    assert "Support level: **Full" in text
    assert "no runtime role guard" not in text
    _assert_names_no_script(text)


def test_agents_skills_have_valid_frontmatter_and_no_claude_namespace():
    skills_root = REPO_ROOT / ".agents" / "skills"
    found = sorted(p.name for p in skills_root.iterdir() if p.is_dir())
    assert found == sorted([*sync_advisory.PORTABLE_SKILLS, "firstwright-setup"])
    for name in found:
        skill_md = (skills_root / name / "SKILL.md").read_text(encoding="utf-8")
        assert skill_md.startswith("---\n"), f"{name}: missing YAML frontmatter"
        assert re.search(rf"^name:\s*{re.escape(name)}\s*$", skill_md, re.MULTILINE), f"{name}: name mismatch"
        assert re.search(r"^description:\s*.+$", skill_md, re.MULTILINE), f"{name}: missing description"
        assert f"firstwright:{name}" not in skill_md


def test_skills_carry_exact_copies_of_the_policy_and_core_code():
    skills = REPO_ROOT / ".agents" / "skills"
    assert (skills / "firstwright-setup" / "policy.md").read_bytes() == (REPO_ROOT / "AGENTS.md").read_bytes()
    assert (skills / "merge-worktree" / "roles.json").read_bytes() == (PLUGIN_ROOT / "roles.json").read_bytes()
    copies = [path for path in skills.glob("*/scripts/*.py") if path.name != "add_policy.py"]
    assert {path.parts[-3] for path in copies} == {"design-research", "firstwright-setup", "handoff", "make-tickets", "merge-worktree"}
    for path in copies:
        own = PLUGIN_ROOT / "skills" / path.relative_to(skills)  # a script that belongs to one skill
        source = own if own.is_file() else SCRIPTS_DIR / path.name
        assert path.read_bytes() == source.read_bytes(), path


@pytest.mark.parametrize(
    "name",
    [
        "firstwright-setup/policy.md",
        "firstwright-setup/scripts/shared_files.py",
        "firstwright-setup/scripts/fwlib.py",
        "firstwright-setup/scripts/add_policy.py",
        "make-tickets/SKILL.md",
        "make-tickets/scripts/tracker_none.py",
        "make-tickets/scripts/fwlib.py",
        "make-tickets/trackers/contract.md",
        "make-tickets/trackers/none.md",
        "merge-worktree/scripts/merge_worktree.py",
        "merge-worktree/scripts/tracker_sync.py",
        "merge-worktree/roles.json",
    ],
)
def test_check_reports_a_changed_or_missing_bundle_file(tmp_path, monkeypatch, name):
    shutil.copy(REPO_ROOT / "AGENTS.md", tmp_path)
    shutil.copytree(REPO_ROOT / ".agents" / "skills", tmp_path / ".agents" / "skills")
    monkeypatch.setattr(sync_advisory, "REPO_ROOT", tmp_path)
    rel = f".agents/skills/{name}"
    copy = tmp_path / rel
    original = copy.read_bytes()
    assert sync_advisory.sync(check=True) == []

    copy.write_bytes(original + b"\n# edited\n")
    assert sync_advisory.sync(check=True) == [rel]
    copy.unlink()
    assert sync_advisory.sync(check=True) == [rel]

    sync_advisory.sync()
    assert copy.read_bytes() == original


def test_setup_skill_covers_every_kind_of_tool():
    text = (REPO_ROOT / ".agents" / "skills" / "firstwright-setup" / "SKILL.md").read_text(encoding="utf-8")
    for command in (
        "codex plugin marketplace add krishgx/firstwright",
        "codex plugin add firstwright@firstwright",
        "agy plugin install https://github.com/krishgx/firstwright",
        "/firstwright:setup",
        "/plugin marketplace add krishgx/firstwright",
        "/plugin install firstwright@firstwright",
        "scripts/add_policy.py",
        "context.fileName",  # Gemini CLI and Aider do not read AGENTS.md until the user sets it
        "read: AGENTS.md",
        'python3 "<root>/adapters/remove_old_install.py" codex',
        'python3 "<root>/adapters/remove_old_install.py" antigravity',
        'python3 "<root>/adapters/codex/setup.py" remove',
        "agy plugin uninstall firstwright",
        "<!-- firstwright:begin",
    ):
        assert command in text


def test_sync_leaves_python_and_finder_caches_alone(tmp_path):
    """A bundled script run from here can leave them, and git ignores them."""
    repo = tmp_path / "repo"
    for part in (".agents/skills", "adapters/skills", "plugins/firstwright", "scripts"):
        shutil.copytree(REPO_ROOT / part, repo / part, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO_ROOT / "AGENTS.md", repo)
    cache = repo / ".agents" / "skills" / "merge-worktree" / "scripts" / "__pycache__" / "fwlib.cpython-312.pyc"
    cache.parent.mkdir()
    for path in (cache, repo / ".agents" / "skills" / ".DS_Store"):
        path.write_bytes(b"cache")
    for args in (["--check"], []):
        proc = subprocess.run([sys.executable, str(repo / "scripts" / "sync_advisory.py"), *args], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr
    assert cache.is_file()


def test_test_automator_handles_non_github_ci():
    text = (PLUGIN_ROOT / "agents" / "test-automator.md").read_text(encoding="utf-8")
    assert "GitLab" in text or "glab" in text
    assert "gh run list" in text


def test_doctor_reports_support_level_and_surface_gaps(run_script, tmp_path):
    doctor = SCRIPTS_DIR / "doctor.py"
    wrapper = tmp_path / "doc.py"
    wrapper.write_text(
        f"import runpy, sys\nsys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(doctor)!r}, '--claude-version', '2.1.337']\n"
        f"runpy.run_path({str(doctor)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    res = run_script(wrapper, stdin="")
    assert res.code == 0, res.stderr
    assert "Support level: Full (Claude Code)" in res.stdout
    assert "Desktop SSH/WSL" in res.stdout
    assert "--bare" in res.stdout


def test_cache_files_beside_a_skills_own_script_are_not_copied():
    cache = PLUGIN_ROOT / "skills" / "design-research" / "scripts" / "__pycache__" / "advisory-test.pyc"
    cache.parent.mkdir(exist_ok=True)
    cache.write_bytes(b"\x00")
    try:
        assert not [path for path in sync_advisory.expected_skill_files() if "__pycache__" in path.parts]
    finally:
        cache.unlink()
