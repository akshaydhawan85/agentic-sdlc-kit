"""Shared loaders for validate.py and export.py. Standard library only."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
STANDARD_PREFIXES = ("SEC", "API", "ERR", "LOG", "OBS", "TST", "DEP", "LLM")
STANDARD_ID = re.compile(r"^[A-Z]{3}-\d{2}$")
CATEGORY_HEADING = re.compile(r"^# (?P<title>.+) \((?P<prefix>[A-Z]{3})\)\s*$")
RULE_HEADING = re.compile(r"^## (?P<id>\S+): (?P<title>.+?)\s*$")
FIELD_LINE = re.compile(r"^- \*\*(?P<field>Statement|Why|Check):\*\* (?P<text>.+)$")


class KitError(ValueError):
    """A source file is malformed."""


@dataclass(frozen=True)
class StandardRule:
    id: str
    title: str
    statement: str
    why: str
    check: str


@dataclass(frozen=True)
class Category:
    slug: str
    title: str
    prefix: str
    intro: str
    rules: tuple[StandardRule, ...]
    path: Path


@dataclass(frozen=True)
class Skill:
    plugin: str
    name: str
    description: str
    body: str
    path: Path


def read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KitError(f"{path}: cannot parse JSON ({exc})") from exc


def parse_frontmatter(text: str, where: str) -> tuple[dict[str, str], str]:
    """Parse the flat `key: value` YAML subset used by agents, skills and commands."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise KitError(f"{where}: missing frontmatter (first line must be ---)")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration as exc:
        raise KitError(f"{where}: frontmatter is not closed with ---") from exc
    meta: dict[str, str] = {}
    for lineno, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key):
            raise KitError(f"{where}:{lineno}: expected 'key: value'")
        if key in meta:
            raise KitError(f"{where}:{lineno}: duplicate key {key!r}")
        quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in "'\""
        if quoted:
            value = value[1:-1]
        elif ": " in value or value.endswith(":") or (value[:1] and value[0] in "&*!|>%@`{[#"):
            raise KitError(f"{where}:{lineno}: value for {key!r} needs quotes to be valid YAML")
        meta[key] = value
    body = "\n".join(lines[end + 1 :]).strip("\n") + "\n"
    return meta, body


def plugin_dirs(root: Path = ROOT) -> list[Path]:
    return sorted(p for p in (root / "plugins").iterdir() if (p / ".claude-plugin" / "plugin.json").is_file())


def _rule_from(path: Path, entry: dict[str, str]) -> StandardRule:
    missing = [f for f in ("Statement", "Why", "Check") if f not in entry]
    if missing:
        raise KitError(f"{path}: {entry['id']} is missing {', '.join(missing)}")
    return StandardRule(entry["id"], entry["title"], entry["Statement"], entry["Why"], entry["Check"])


def parse_category(path: Path) -> Category:
    """Parse one standards file: '# Title (PFX)', an intro, then '## PFX-NN: title' sections."""
    lines = path.read_text(encoding="utf-8").splitlines()
    m = CATEGORY_HEADING.match(lines[0]) if lines else None
    if not m:
        raise KitError(f"{path}: first line must be '# Title (PFX)'")
    intro_lines: list[str] = []
    rules: list[StandardRule] = []
    current: dict[str, str] | None = None
    for lineno, line in enumerate(lines[1:], start=2):
        heading = RULE_HEADING.match(line)
        if heading:
            if current is not None:
                rules.append(_rule_from(path, current))
            current = {"id": heading["id"], "title": heading["title"]}
            continue
        if current is None:
            if line.strip():
                intro_lines.append(line.strip())
            continue
        field = FIELD_LINE.match(line)
        if field:
            if field["field"] in current:
                raise KitError(f"{path}:{lineno}: duplicate {field['field']} in {current['id']}")
            current[field["field"]] = field["text"].strip()
        elif line.strip():
            raise KitError(f"{path}:{lineno}: unexpected line in {current['id']}: {line.strip()[:60]}")
    if current is not None:
        rules.append(_rule_from(path, current))
    return Category(path.stem, m["title"], m["prefix"], " ".join(intro_lines), tuple(rules), path)


def load_categories(root: Path = ROOT) -> list[Category]:
    """Parse plugins/engineering-standards/standards/*.md, ordered by STANDARD_PREFIXES."""
    std_dir = root / "plugins" / "engineering-standards" / "standards"
    categories = [parse_category(path) for path in sorted(std_dir.glob("*.md"))]
    order = {prefix: i for i, prefix in enumerate(STANDARD_PREFIXES)}
    return sorted(categories, key=lambda c: (order.get(c.prefix, len(order)), c.slug))


def load_skills(root: Path = ROOT) -> list[Skill]:
    skills: list[Skill] = []
    for plugin in plugin_dirs(root):
        for path in sorted((plugin / "skills").glob("*/SKILL.md")):
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"), str(path.relative_to(root)))
            skills.append(Skill(plugin.name, meta.get("name", ""), meta.get("description", ""), body, path))
    return skills


def load_guard_module(root: Path = ROOT) -> ModuleType:
    """Import the guard from its file so validate/export use the same rule compiler as the hook."""
    path = root / "plugins" / "sdlc-guardrails" / "hooks" / "guard.py"
    spec = importlib.util.spec_from_file_location("sdlc_guard", path)
    if spec is None or spec.loader is None:
        raise KitError(f"{path}: cannot import")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while the class is created
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module


def load_guard_rules(root: Path = ROOT) -> list[dict[str, object]]:
    path = root / "plugins" / "sdlc-guardrails" / "hooks" / "rules.json"
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise KitError(f"{path}: expected an object with a 'rules' list")
    return data["rules"]
