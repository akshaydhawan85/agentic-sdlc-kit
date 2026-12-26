"""Tests for tools/validate.py: the real tree passes and each class of mistake is reported."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

import validate
from conftest import REPO


def test_repository_validates() -> None:
    rep = validate.validate(REPO)
    assert rep.errors == []
    assert rep.counts["plugins"] == 4
    assert rep.counts["agents"] == 7
    assert rep.counts["guard rules"] == 18
    assert rep.counts["standards"] >= 40


def test_main_exit_codes(repo_copy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert validate.main(["--root", str(repo_copy)]) == 0
    assert "validate: OK" in capsys.readouterr().out
    (repo_copy / ".claude-plugin" / "marketplace.json").write_text("{", encoding="utf-8")
    assert validate.main(["--root", str(repo_copy)]) == 1


def _edit(rel: str, old: str, new: str) -> Callable[[Path], None]:
    def apply(root: Path) -> None:
        path = root / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, f"fixture drift: {old!r} not in {rel}"
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    return apply


def _edit_json(rel: str, change: Callable[[dict], None]) -> Callable[[Path], None]:
    def apply(root: Path) -> None:
        path = root / rel
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    return apply


def _remove(rel: str) -> Callable[[Path], None]:
    def apply(root: Path) -> None:
        target = root / rel
        shutil.rmtree(target) if target.is_dir() else target.unlink()

    return apply


def _add_orphan_plugin(root: Path) -> None:
    manifest = root / "plugins" / "orphan" / ".claude-plugin" / "plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"name": "orphan", "version": "0.1.0"}', encoding="utf-8")


STD = "plugins/engineering-standards/standards"
AGENTS = "plugins/role-agents/agents"
RULES = "plugins/sdlc-guardrails/hooks/rules.json"

BROKEN = [
    ("marketplace lists a missing plugin", _remove("plugins/delivery-skills"), "has no .claude-plugin/plugin.json"),
    ("plugin not in marketplace", _add_orphan_plugin, "not listed in marketplace.json"),
    (
        "plugin name mismatch",
        _edit("plugins/role-agents/.claude-plugin/plugin.json", '"name": "role-agents"', '"name": "roles"'),
        "to match the marketplace entry",
    ),
    ("duplicate standard id", _edit(f"{STD}/api.md", "## API-02:", "## API-01:"), "duplicate standard ID API-01"),
    ("malformed standard id", _edit(f"{STD}/api.md", "## API-02:", "## API-2:"), "not a well-formed ID"),
    ("wrong prefix in file", _edit(f"{STD}/api.md", "## API-02:", "## SEC-99:"), "does not use the file's prefix"),
    ("standard missing a field", _edit(f"{STD}/api.md", "- **Why:** A reviewed", "- A reviewed"), "unexpected line"),
    ("agent with bad model", _edit(f"{AGENTS}/planner.md", "model: opus", "model: gpt"), "model must be one of"),
    ("agent missing tools", _edit(f"{AGENTS}/planner.md", "tools: Read, Grep, Glob\n", ""), "needs 'tools'"),
    ("agent name mismatch", _edit(f"{AGENTS}/planner.md", "name: planner", "name: plan"), "must match the file name"),
    ("agent without frontmatter", _edit(f"{AGENTS}/planner.md", "---\nname", "name"), "missing frontmatter"),
    (
        "unquoted colon in frontmatter",
        _edit(f"{AGENTS}/planner.md", "description: Turns", "description: Note: turns"),
        "needs quotes",
    ),
    (
        "skill name mismatch",
        _edit("plugins/delivery-skills/skills/write-adr/SKILL.md", "name: write-adr", "name: adr"),
        "must match the directory",
    ),
    (
        "citation of an unknown standard",
        _edit(f"{AGENTS}/planner.md", "(API-01, API-02)", "(API-01, API-77)"),
        "cites API-77",
    ),
    (
        "hook points at a missing file",
        _edit("plugins/sdlc-guardrails/hooks/hooks.json", "hooks/guard.py", "hooks/missing.py"),
        "references missing file hooks/missing.py",
    ),
    (
        "duplicate guard rule id",
        _edit_json(RULES, lambda d: d["rules"][1].update(id=d["rules"][0]["id"])),
        "duplicate id GUARD-D01",
    ),
    (
        "guard rule with bad regex",
        _edit_json(RULES, lambda d: d["rules"][0]["patterns"][0].update(any_arg=["("])),
        "bad regex",
    ),
    ("guard rules missing", _remove(RULES), "rules.json: missing"),
]


@pytest.mark.parametrize(("label", "mutate", "message"), BROKEN, ids=[b[0] for b in BROKEN])
def test_broken_trees_are_reported(repo_copy: Path, label: str, mutate: Callable[[Path], None], message: str) -> None:
    mutate(repo_copy)
    errors = validate.validate(repo_copy).errors
    assert any(message in e for e in errors), f"{label}: expected {message!r} in {errors}"
