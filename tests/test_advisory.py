"""Tests for universal Advisory tier (AGENTS.md, .agents/skills/, non-GitHub CI, doctor support line)."""

import re
import shutil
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


def test_setup_skill_carries_exact_copies_of_the_policy_and_core_code():
    bundle = REPO_ROOT / ".agents" / "skills" / "firstwright-setup"
    assert (bundle / "policy.md").read_bytes() == (REPO_ROOT / "AGENTS.md").read_bytes()
    for name in ("shared_files.py", "fwlib.py"):
        assert (bundle / "scripts" / name).read_bytes() == (SCRIPTS_DIR / name).read_bytes()


@pytest.mark.parametrize("name", ["policy.md", "scripts/shared_files.py", "scripts/fwlib.py", "scripts/add_policy.py"])
def test_check_reports_a_changed_or_missing_bundle_file(tmp_path, monkeypatch, name):
    shutil.copy(REPO_ROOT / "AGENTS.md", tmp_path)
    shutil.copytree(REPO_ROOT / ".agents" / "skills", tmp_path / ".agents" / "skills")
    monkeypatch.setattr(sync_advisory, "REPO_ROOT", tmp_path)
    rel = f".agents/skills/firstwright-setup/{name}"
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
    ):
        assert command in text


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
