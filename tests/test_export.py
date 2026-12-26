"""Tests for tools/export.py: committed exports are current, complete and deterministic."""

from __future__ import annotations

import re
from pathlib import Path

import export
import kitlib
from conftest import REPO


def test_committed_exports_are_up_to_date() -> None:
    assert export.check(REPO) == []


def test_build_is_deterministic() -> None:
    assert export.build(REPO) == export.build(REPO)


def test_exports_cover_every_standard_rule_and_skill() -> None:
    files = export.build(REPO)
    agents_md = files[export.CODEX_FILE]
    cursor = "\n".join(v for k, v in files.items() if k.startswith(export.CURSOR_RULES))
    for cat in kitlib.load_categories(REPO):
        for rule in cat.rules:
            assert f"{rule.id}: {rule.title}" in agents_md
            assert f"{rule.id}: {rule.title}" in cursor
    for rule in kitlib.load_guard_rules(REPO):
        assert str(rule["id"]) in agents_md
        assert str(rule["id"]) in files[f"{export.CURSOR_RULES}/guardrails.mdc"]
    for skill in kitlib.load_skills(REPO):
        assert f"Workflow: {skill.name}" in agents_md
        assert f"{export.CURSOR_RULES}/workflow-{skill.name}.mdc" in files


def test_cursor_rules_have_valid_frontmatter() -> None:
    for rel, content in export.build(REPO).items():
        if not rel.endswith(".mdc"):
            continue
        meta, body = kitlib.parse_frontmatter(content, rel)
        assert meta["description"]
        assert meta["alwaysApply"] in ("true", "false")
        assert export.NOTICE in body
    guardrails = export.build(REPO)[f"{export.CURSOR_RULES}/guardrails.mdc"]
    assert "alwaysApply: true" in guardrails


def test_check_detects_drift_and_write_fixes_it(repo_copy: Path) -> None:
    assert export.check(repo_copy) == []
    std = repo_copy / "plugins/engineering-standards/standards/security.md"
    std.write_text(std.read_text(encoding="utf-8").replace("Keep secrets out", "Keep all secrets out"), "utf-8")
    stale = repo_copy / "exports" / "cursor" / ".cursor" / "rules" / "old.mdc"
    stale.write_text("x", encoding="utf-8")
    problems = export.check(repo_copy)
    assert "out of date: exports/codex/AGENTS.md" in problems
    assert "stale: exports/cursor/.cursor/rules/old.mdc" in problems
    assert export.main(["--check", "--root", str(repo_copy)]) == 1
    assert export.main(["--root", str(repo_copy)]) == 0
    assert export.check(repo_copy) == []
    assert not stale.exists()


def test_shift_headings_skips_code_fences() -> None:
    text = "# Title\n\n## Section\n\n```markdown\n# Not a heading\n```\n"
    shifted = export.shift_headings(text, 2)
    assert "Title" not in shifted
    assert "#### Section" in shifted
    assert "\n# Not a heading\n" in shifted


def test_agents_md_heading_levels_nest() -> None:
    agents_md = export.build(REPO)[export.CODEX_FILE]
    levels = [len(m.group(1)) for m in re.finditer(r"^(#{1,6}) ", _strip_fences(agents_md), re.M)]
    assert levels[0] == 1
    assert all(b - a <= 1 for a, b in zip(levels, levels[1:], strict=False))


def _strip_fences(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
