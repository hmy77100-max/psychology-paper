from __future__ import annotations

from dataclasses import dataclass
import json
import re
from pathlib import Path
from typing import Any


PROFILE = "JOURNAL_PROFILE.md"
PROFILE_DRAFT = "JOURNAL_PROFILE.candidate.md"
LOCAL_CHOICES = "choices.json"


def validate_offsets(spans, length=None):
    if not isinstance(spans, list) or not spans:
        raise ValueError("Exact source spans are required")
    previous = 0
    for span in spans:
        if (not isinstance(span, list) or len(span) != 2 or
                any(type(n) is not int for n in span)):
            raise ValueError("Source spans require two integer offsets")
        start, end = span
        if not 0 <= previous <= start < end or (length is not None and end > length):
            raise ValueError("Source spans must be ordered, non-overlapping and within extraction")
        previous = end


def local_workspace(root: Path):
    """Share a single position index. Delivery metadata is never author consent."""
    path = root.resolve() / ".psychology-paper" / LOCAL_CHOICES
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Invalid local choices location")
    if not path.exists():
        return None, {"schema": "pp-local-choices-v1", "approved_decisions": []}
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if (not isinstance(data, dict) or data.get("schema") != "pp-local-choices-v1"
            or not isinstance(data.get("approved_decisions"), list)):
        raise ValueError("Unrecognized standalone choices file")
    paths = set()
    for item in data["approved_decisions"]:
        if (not isinstance(item, dict) or item.get("source") != "user"
                or item.get("status") not in ("APPROVED", "RETAINED")
                or any(not isinstance(item.get(k), str) or not item[k].strip()
                       for k in ("path", "unit_id", "heading", "sha256", "original_sha256", "author_response"))
                or not re.fullmatch(r"\d{5}-candidate-[a-f0-9]{16}\.txt", item["path"])
                or item["path"] in paths):
            raise ValueError("Invalid or ambiguous standalone choice")
        paths.add(item["path"])
    results = data.get("result_choices", {})
    if not isinstance(results, dict) or any(
        not isinstance(row, dict) or not isinstance(row.get("unit"), dict) or row["unit"].get("id") != uid
        or not isinstance(row.get("author_response"), str) or not row["author_response"].strip()
        or not isinstance(row.get("selected_results"), list) or not row["selected_results"]
        or any(not isinstance(row.get(k), dict) or not row[k].get("path") or not row[k].get("sha256")
               for k in ("source", "run")) for uid, row in results.items()
    ):
        raise ValueError("Invalid result field selection")
    candidates = data.get("candidates", {})
    if not isinstance(candidates, dict):
        raise ValueError("Invalid local candidate index")
    for name, row in candidates.items():
        if (not re.fullmatch(r"\d{5}-candidate-[a-f0-9]{16}\.txt", name) or not isinstance(row, dict)
                or not isinstance(row.get("source"), str) or not row["source"].strip()
                or not isinstance(row.get("revised"), list)
                or any(not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
                       for v in [row.get("sha256"), row.get("original"), *row["revised"]])
                or ("superseded_by" in row and (not isinstance(row["superseded_by"], str)
                    or row["superseded_by"] not in candidates
                    or row["superseded_by"] == name or name in paths))):
            raise ValueError("Invalid or conflicting local candidate index")
        try:
            validate_offsets(row.get("spans"))
        except ValueError as exc:
            raise ValueError(f"Invalid local candidate index for {name}: {exc}") from exc
    return raw, data


def local_choices(root: Path) -> tuple[bytes | None, list[dict]]:
    raw, data = local_workspace(root)
    return raw, data["approved_decisions"]


def write_local_workspace(root, before, data):
    """Writer holds the existing .pp-candidate.lock, including during promotion."""
    from analysis_registry import atomic_write, Conflict

    root = root.resolve()
    directory = root / ".psychology-paper"
    created = not directory.exists()
    directory.mkdir(exist_ok=True)
    path = directory / LOCAL_CHOICES
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Invalid local choices location")
    try:
        atomic_write(path, json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), before)
        if local_workspace(root)[1] != data:
            raise ValueError("Could not read back the local index")
    except Conflict as exc:
        raise ValueError("Local choices changed during review") from exc
    finally:
        if created and not any(directory.iterdir()):
            directory.rmdir()


@dataclass(frozen=True)
class Violation:
    rule_id: str
    message: str
    source_path: Path


def extract_json_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    return parse_frontmatter(path.read_text(encoding="utf-8"), path)


def parse_frontmatter(text: str, path: Path) -> tuple[dict[str, Any], str]:
    start = re.match(r"---\r?\n", text)
    if not start:
        raise ValueError(f"Missing JSON frontmatter: {path}")
    closing = re.search(r"\r?\n---\r?\n", text)
    if not closing:
        raise ValueError(f"Unclosed JSON frontmatter: {path}")
    data = json.loads(text[start.end():closing.start()])
    if not isinstance(data, dict):
        raise ValueError(f"Frontmatter must be an object: {path}")
    return data, text[closing.end():]


def render_json_frontmatter(data: dict[str, Any], body: str) -> str:
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    return f"---\n{payload}\n---\n{body.lstrip()}"


def standalone_journal(root: Path) -> dict | None:
    """Allow only explicitly marked standalone records before project intake."""
    root = root.resolve()
    directory = root / ".psychology-paper"
    if not directory.is_dir() or directory.resolve() != directory:
        raise ValueError("Invalid project directory")
    entries = {p.name: p for p in directory.iterdir()}
    if not entries or set(entries) - {PROFILE, PROFILE_DRAFT, LOCAL_CHOICES}:
        raise ValueError("Incomplete project: missing .psychology-paper/PROJECT.md")
    if entries.pop(LOCAL_CHOICES, None) is not None:
        local_choices(root)
    approved = None
    for name, path in entries.items():
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid journal location")
        data, _ = extract_json_frontmatter(path)
        if (data.get("scope") != "standalone" or not str(data.get("journal_name") or "").strip()
                or data.get("status") != ("approved" if name == PROFILE else "candidate")):
            raise ValueError("Incomplete project or unknown journal profile owner")
        if name == PROFILE:
            approved = data
    return approved


def journal_document(data: dict, body: str) -> str:
    """Preserve the exact reviewed body, including leading and trailing whitespace."""
    return render_json_frontmatter(data, "") + body


def pending_journal(root: Path) -> dict:
    """Return only the handle for the exact draft. A pending profile provides no style guidance."""
    import hashlib

    root = Path(root).resolve()
    path = root / ".psychology-paper" / PROFILE_DRAFT
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        return {}
    try:
        raw = path.read_bytes()
        header, _ = parse_frontmatter(raw.decode("utf-8"), path)
        if header.get("status") != "candidate" or not header.get("journal_name"):
            return {}
        return {"pending_journal": {
            "journal_name": header["journal_name"], "path": path.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "next_action": 'Only for author approval of this preview, use revision_check.py journal --save '
                           '--intent APPROVE_CURRENT --record - --author-response "<actual reply>" '
                           'with its sha256. Use only confirmed observations for revision.'}}
    except (OSError, ValueError, AttributeError):
        return {"journal_notice": "Reopen the journal preview before using it."}


def journal_guidance(root: Path, section: str | None) -> dict:
    """Deliver approved observations only, never submission policy or draft text."""
    root = Path(root).resolve()
    directory = root / ".psychology-paper"
    state = directory / "PROJECT.md"
    if not directory.is_dir() or directory.resolve() != directory:
        return {}
    try:
        profile = directory / PROFILE
        if state.is_symlink():
            return {}
        if state.is_file():
            project, _ = extract_json_frontmatter(state)
            target = project.get("journal") or {}
            ref = project.get("optional_state_files", {}).get("journal_profile")
            if (not ref or project.get("schema") != "psychology-paper-project"
                    or project.get("schema_version") != 1
                    or (root / project["project_root"]).resolve() != root
                    or target.get("status") != "USER_CONFIRMED"):
                return {}
            profile = root / ref
            if profile.is_symlink() or not profile.resolve().is_relative_to(root):
                return {}
            data, body = extract_json_frontmatter(profile)
            if data.get("journal_name") != target.get("name"):
                return {}
        else:
            if profile.is_symlink() or not profile.is_file():
                return {}
            data, body = extract_json_frontmatter(profile)
            if data.get("scope") != "standalone":
                return {}
        if data.get("status") != "approved" or not data.get("journal_name"):
            return {}
        rows = data.get("observed_style", [])
        if not isinstance(rows, list):
            return {}
        selected = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            allowed = item.get("sections", [])
            if isinstance(allowed, list) and (not allowed or section in allowed) and item not in selected:
                selected.append(item)
        guidance = {"journal_name": data["journal_name"], "observed_style": selected}
        # Older profiles recorded the writing observations in a separate Markdown section.
        if not any(isinstance(i, dict) and i.get("observation") for i in rows):
            match = re.search(r"^##?\s*[^\n]*(?:写作基准|写作风格|Observed style|Writing style)[^\n]*\n"
                              r"(.+?)(?=^#{1,2} |\Z)", body, flags=re.M | re.S | re.I)
            if match:
                guidance["legacy_style"] = match[1].strip()
        if selected or guidance.get("legacy_style"):
            return {"journal_guidance": guidance}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # Optional style cannot promote an incomplete project or authorize revision.
        return {"journal_notice": "Check the project or profile before using journal observations."}
    return {}


def load_state_rules(path: Path, expected_version: int = 1) -> dict[str, Any]:
    data, _ = extract_json_frontmatter(path)
    if data.get("schema") != "psychology-paper-state-rules":
        raise ValueError(f"Unsupported rule schema: {path}")
    if data.get("version") != expected_version:
        raise ValueError(f"Unsupported rule version: {path}")
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError(f"Rules must be a list: {path}")
    ids = [rule.get("id") for rule in rules if isinstance(rule, dict)]
    if len(ids) != len(rules) or len(ids) != len(set(ids)) or any(not value for value in ids):
        raise ValueError(f"Rule IDs must be unique and non-empty: {path}")
    return data


def _value_at(record: dict[str, Any], path: str) -> Any:
    value: Any = record
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _atom_matches(record: dict[str, Any], atom: dict[str, Any]) -> bool:
    actual = _value_at(record, atom["path"])
    expected = atom.get("value")
    operation = atom["op"]
    if operation == "eq":
        return actual == expected
    if operation == "ne":
        return actual != expected
    if operation == "in":
        return actual in expected
    if operation == "not_in":
        return actual not in expected
    if operation == "exists":
        return (actual is not None) is bool(expected)
    raise ValueError(f"Unsupported rule operator: {operation}")


def evaluate_rules(
    context: dict[str, Any],
    rules: dict[str, Any],
    component: str,
    source_path: Path,
) -> list[Violation]:
    violations: list[Violation] = []
    for rule in rules["rules"]:
        if component not in rule["components"]:
            continue
        target = _value_at(context, rule["scope"])
        if not isinstance(target, dict):
            continue
        all_match = all(_atom_matches(target, atom) for atom in rule.get("all", []))
        any_atoms = rule.get("any", [])
        any_match = not any_atoms or any(_atom_matches(target, atom) for atom in any_atoms)
        if all_match and any_match:
            violations.append(Violation(rule["id"], rule["message"], source_path))
    return violations
