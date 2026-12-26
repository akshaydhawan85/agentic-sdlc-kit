#!/usr/bin/env python3
"""Validate the marketplace: manifests, frontmatter, standard IDs, hooks and guard rules.

Usage: python tools/validate.py [--root PATH]
Exit status 0 when everything is valid, 1 otherwise. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from kitlib import (
    ROOT,
    STANDARD_ID,
    STANDARD_PREFIXES,
    KitError,
    load_categories,
    load_guard_module,
    parse_frontmatter,
    read_json,
)

NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MODELS = {"haiku", "sonnet", "opus", "inherit"}
HOOK_EVENTS = {"PreToolUse", "PostToolUse", "UserPromptSubmit", "Notification", "Stop", "SubagentStop",
               "SessionStart", "SessionEnd", "PreCompact"}  # fmt: skip
CITED_ID = re.compile(r"\b(?:" + "|".join(STANDARD_PREFIXES) + r")-\d{2}\b")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.counts: dict[str, int] = {}

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def check_marketplace(root: Path, rep: Report) -> list[Path]:
    path = root / ".claude-plugin" / "marketplace.json"
    try:
        data = read_json(path)
    except KitError as exc:
        rep.error(str(exc))
        return []
    if not isinstance(data, dict):
        rep.error(f"{_rel(path, root)}: must be an object")
        return []
    if not isinstance(data.get("name"), str) or not NAME.match(data["name"]):
        rep.error(f"{_rel(path, root)}: 'name' must be kebab-case")
    owner = data.get("owner")
    if not isinstance(owner, dict) or not isinstance(owner.get("name"), str) or not owner["name"].strip():
        rep.error(f"{_rel(path, root)}: 'owner.name' is required")
    entries = data.get("plugins")
    if not isinstance(entries, list) or not entries:
        rep.error(f"{_rel(path, root)}: 'plugins' must be a non-empty list")
        return []

    listed: list[Path] = []
    seen: set[str] = set()
    for i, entry in enumerate(entries):
        where = f"{_rel(path, root)}: plugins[{i}]"
        if not isinstance(entry, dict):
            rep.error(f"{where}: must be an object")
            continue
        name, source = entry.get("name"), entry.get("source")
        if not isinstance(name, str) or not NAME.match(name):
            rep.error(f"{where}: 'name' must be kebab-case")
            continue
        if name in seen:
            rep.error(f"{where}: duplicate plugin name {name!r}")
        seen.add(name)
        if not isinstance(source, str) or not source.startswith("./"):
            rep.error(f"{where}: 'source' must be a relative path starting with ./")
            continue
        plugin_dir = (root / source).resolve()
        manifest_path = plugin_dir / ".claude-plugin" / "plugin.json"
        if not manifest_path.is_file():
            rep.error(f"{where}: {source} has no .claude-plugin/plugin.json")
            continue
        try:
            manifest = read_json(manifest_path)
        except KitError as exc:
            rep.error(str(exc))
            continue
        if not isinstance(manifest, dict) or manifest.get("name") != name:
            rep.error(f"{_rel(manifest_path, root)}: 'name' must be {name!r} to match the marketplace entry")
        elif entry.get("version") and manifest.get("version") != entry.get("version"):
            rep.error(f"{_rel(manifest_path, root)}: version {manifest.get('version')!r} != marketplace "
                      f"{entry.get('version')!r}")  # fmt: skip
        listed.append(plugin_dir)
        rep.count("plugins")

    on_disk = {p.resolve() for p in (root / "plugins").glob("*/.claude-plugin/plugin.json")}
    for orphan in sorted(on_disk - {p / ".claude-plugin" / "plugin.json" for p in listed}):
        rep.error(f"{_rel(orphan, root)}: plugin exists but is not listed in marketplace.json")
    return listed


def check_frontmatter(plugin_dir: Path, root: Path, rep: Report) -> list[tuple[Path, str]]:
    texts: list[tuple[Path, str]] = []
    for path in sorted((plugin_dir / "agents").glob("*.md")):
        where = _rel(path, root)
        try:
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"), where)
        except KitError as exc:
            rep.error(str(exc))
            continue
        for key in ("name", "description", "tools", "model"):
            if not meta.get(key):
                rep.error(f"{where}: frontmatter needs '{key}'")
        if meta.get("name") and meta["name"] != path.stem:
            rep.error(f"{where}: name {meta['name']!r} must match the file name {path.stem!r}")
        if meta.get("model") and meta["model"] not in MODELS:
            rep.error(f"{where}: model must be one of {sorted(MODELS)}")
        if "Model tier:" not in body:
            rep.error(f"{where}: body must state the model tier rationale ('Model tier: ...')")
        texts.append((path, body))
        rep.count("agents")
    for path in sorted((plugin_dir / "skills").glob("*/SKILL.md")):
        where = _rel(path, root)
        try:
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"), where)
        except KitError as exc:
            rep.error(str(exc))
            continue
        if meta.get("name") != path.parent.name:
            rep.error(f"{where}: name must match the directory {path.parent.name!r}")
        if not NAME.match(meta.get("name", "")):
            rep.error(f"{where}: name must be kebab-case")
        if len(meta.get("description", "")) < 20:
            rep.error(f"{where}: description must say what the skill does and when to use it")
        texts.append((path, body))
        rep.count("skills")
    for path in sorted((plugin_dir / "commands").glob("*.md")):
        where = _rel(path, root)
        try:
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"), where)
        except KitError as exc:
            rep.error(str(exc))
            continue
        if not meta.get("description"):
            rep.error(f"{where}: frontmatter needs 'description'")
        texts.append((path, body))
        rep.count("commands")
    return texts


def check_standards(root: Path, rep: Report) -> set[str]:
    try:
        categories = load_categories(root)
    except KitError as exc:
        rep.error(str(exc))
        return set()
    ids: set[str] = set()
    for cat in categories:
        where = _rel(cat.path, root)
        if cat.prefix not in STANDARD_PREFIXES:
            rep.error(f"{where}: unknown category prefix {cat.prefix!r}")
        if not cat.rules:
            rep.error(f"{where}: has no rules")
        for rule in cat.rules:
            if not STANDARD_ID.match(rule.id):
                rep.error(f"{where}: {rule.id!r} is not a well-formed ID like SEC-01")
            elif not rule.id.startswith(cat.prefix + "-"):
                rep.error(f"{where}: {rule.id} does not use the file's prefix {cat.prefix}")
            if rule.id in ids:
                rep.error(f"{where}: duplicate standard ID {rule.id}")
            ids.add(rule.id)
            rep.count("standards")
    return ids


def check_citations(texts: list[tuple[Path, str]], ids: set[str], root: Path, rep: Report) -> None:
    for path, text in texts:
        for cited in sorted(set(CITED_ID.findall(text)) - ids):
            rep.error(f"{_rel(path, root)}: cites {cited}, which is not a defined standard")


def check_hooks(plugin_dir: Path, root: Path, rep: Report) -> None:
    path = plugin_dir / "hooks" / "hooks.json"
    if not path.is_file():
        return
    try:
        data = read_json(path)
    except KitError as exc:
        rep.error(str(exc))
        return
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or not hooks:
        rep.error(f"{_rel(path, root)}: 'hooks' must be a non-empty object")
        return
    for event, groups in hooks.items():
        if event not in HOOK_EVENTS:
            rep.error(f"{_rel(path, root)}: unknown hook event {event!r}")
        if not isinstance(groups, list):
            rep.error(f"{_rel(path, root)}: {event} must be a list")
            continue
        for group in groups:
            for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if not isinstance(command, str) or not command.strip():
                    rep.error(f"{_rel(path, root)}: {event} hook has no command")
                    continue
                rep.count("hooks")
                for ref in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\s\"']+)", command):
                    if not (plugin_dir / ref).is_file():
                        rep.error(f"{_rel(path, root)}: hook command references missing file {ref}")


def check_guard_rules(root: Path, rep: Report) -> None:
    rules_path = root / "plugins" / "sdlc-guardrails" / "hooks" / "rules.json"
    if not rules_path.is_file():
        rep.error(f"{_rel(rules_path, root)}: missing")
        return
    try:
        guard = load_guard_module(root)
        rules = guard.compile_rules(read_json(rules_path))
    except (KitError, ValueError) as exc:
        rep.error(f"{_rel(rules_path, root)}: {exc}")
        return
    except Exception as exc:  # report, do not crash, if guard.py itself is broken
        rep.error(f"guard.py failed to load: {type(exc).__name__}: {exc}")
        return
    rep.count("guard rules", len(rules))


def validate(root: Path) -> Report:
    rep = Report()
    texts: list[tuple[Path, str]] = []
    for plugin_dir in check_marketplace(root, rep):
        texts.extend(check_frontmatter(plugin_dir, root, rep))
        check_hooks(plugin_dir, root, rep)
    ids = check_standards(root, rep)
    for path in sorted((root / "plugins" / "engineering-standards" / "standards").glob("*.md")):
        texts.append((path, path.read_text(encoding="utf-8")))
    check_citations(texts, ids, root, rep)
    check_guard_rules(root, rep)
    return rep


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    args = parser.parse_args(argv)
    rep = validate(args.root.resolve())
    for msg in rep.errors:
        print(f"error: {msg}", file=sys.stderr)
    if rep.errors:
        print(f"validate: {len(rep.errors)} error(s)", file=sys.stderr)
        return 1
    summary = ", ".join(f"{n} {k}" for k, n in sorted(rep.counts.items()))
    print(f"validate: OK ({summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
