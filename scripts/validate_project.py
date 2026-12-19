from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

from project_state import evaluate_rules, extract_json_frontmatter, load_state_rules


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RULE_PATH = PLUGIN_ROOT / "skills" / ".shared" / "core" / "state-consistency.md"
ALLOWED_OPTIONAL_FILES = {"journal_profile", "analysis_registry", "style_delta"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate psychology-paper project state.")
    parser.add_argument("--project-root", required=True)
    return parser


def _absolute_or_project_path(raw_path: str, project_root: Path) -> Path:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def validate_revision_locations(state: dict[str, Any], root: Path) -> list[str]:
    """Check the links, without treating an editable file as proof of consent."""
    flow = state.get("revision", {})
    if not isinstance(flow, dict) or not isinstance(flow.get("units", []), list):
        return ["Invalid revision plan"]
    errors, locations = [], {}
    by_unit = {d["unit_id"]: d for d in state.get("approved_decisions") or []
               if isinstance(d, dict) and isinstance(d.get("unit_id"), str) and d.get("path")
               and d.get("status") in ("APPROVED", "RETAINED")}
    for unit in flow.get("units", []):
        if not isinstance(unit, dict):
            errors.append("Invalid revision unit")
            continue
        uid = unit.get("id")
        for key in ("candidate_location", "review_location"):
            if key not in unit:
                continue
            loc = unit[key]
            if (not isinstance(loc, dict) or not isinstance(loc.get("path"), str)
                    or not loc["path"].strip() or not isinstance(loc.get("heading"), str)
                    or not loc["heading"].strip()):
                errors.append(f"{uid}: invalid {key}")
                continue
            path = _absolute_or_project_path(loc["path"], root)
            if not path.is_relative_to(root) or path.is_relative_to(root / ".psychology-paper") or path.suffix.lower() != ".txt":
                errors.append(f"{uid}: invalid batch path")
            part, total = loc.get("part", 1), loc.get("total", 1)
            anchors = loc.get("anchors")
            if (type(part) is not int or type(total) is not int or not 1 <= part <= total
                    or ("part" in loc) != ("total" in loc)
                    or (anchors is not None and (not isinstance(anchors, list) or len(anchors) != total
                        or not all(isinstance(a, str) and a.strip() for a in anchors)
                        or len(set(anchors)) != total))):
                errors.append(f"{uid}: invalid selector in {loc['path']}")
                continue
            shape = (loc["heading"], total, anchors)
            schema, seen = locations.setdefault(path, (shape, set()))
            if schema != shape or part in seen:
                errors.append(f"{uid}: ambiguous passage in {loc['path']}")
            seen.add(part)
        prior = by_unit.get(uid)
        if unit.get("live_choice") or (prior and unit.get("candidate_location")):
            selected = unit.get("candidate_location")
            if prior and (not isinstance(selected, dict) or not selected.get("path")
                          or not isinstance(prior["path"], str) or prior["status"] != unit.get("status")
                          or _absolute_or_project_path(prior["path"], root) != _absolute_or_project_path(selected["path"], root)):
                errors.append(f"{uid}: the recorded author choice points to another batch")
            if (not unit.get("candidate_location") or unit.get("approval_binding")
                    or unit.get("status") not in ("APPROVED", "RETAINED")
                    or not str(unit.get("author_response") or "").strip()
                    or unit.get("source_sha256") != state.get("source_sha256")):
                errors.append(f"{uid}: current author choice has no matching batch or source")
    return errors


def validate_state(state: dict[str, Any], project_root: Path) -> list[str]:
    errors: list[str] = []
    if state.get("schema") != "psychology-paper-project":
        errors.append("Unsupported project schema")
    if state.get("schema_version") != 1:
        errors.append("Unsupported project schema version")

    configured_root = state.get("project_root")
    if not configured_root:
        errors.append("project_root is empty")
    else:
        resolved_root = _absolute_or_project_path(str(configured_root), project_root)
        if resolved_root != project_root:
            errors.append("project_root does not match the validated directory")

    manuscript_value = state.get("authoritative_manuscript")
    manuscript: Path | None = None
    if not manuscript_value:
        errors.append("authoritative_manuscript is empty")
    else:
        manuscript = _absolute_or_project_path(str(manuscript_value), project_root)
        if not manuscript.is_absolute() or not manuscript.is_file():
            errors.append("authoritative_manuscript is not an existing file")

    sources = state.get("sources")
    authoritative_sources: list[dict[str, Any]] = []
    if not isinstance(sources, list):
        errors.append("sources must be a list")
    else:
        authoritative_sources = [
            source
            for source in sources
            if isinstance(source, dict) and source.get("role") == "AUTHORITATIVE"
        ]
        if len(authoritative_sources) != 1:
            errors.append("exactly one AUTHORITATIVE source is required")
        elif manuscript is not None:
            source_path = _absolute_or_project_path(
                str(authoritative_sources[0].get("path", "")), project_root
            )
            if source_path != manuscript:
                errors.append("AUTHORITATIVE source path does not match authoritative_manuscript")

    optional_files = state.get("optional_state_files")
    analysis_registry_path: Path | None = None
    if not isinstance(optional_files, dict):
        errors.append("optional_state_files must be an object")
    else:
        for key, value in optional_files.items():
            if value is None:
                continue
            if key not in ALLOWED_OPTIONAL_FILES:
                errors.append(f"Unsupported optional state file: {key}")
                continue
            optional_path = _absolute_or_project_path(str(value), project_root)
            if not optional_path.is_file():
                errors.append(f"optional state file does not exist: {key}")
            elif key == "analysis_registry":
                analysis_registry_path = optional_path

    if analysis_registry_path is not None:
        try:
            registry, _ = extract_json_frontmatter(analysis_registry_path)
        except (OSError, ValueError) as exc:
            errors.append(f"analysis registry is invalid: {exc}")
        else:
            if registry.get("schema") != "psychology-paper-analysis-registry":
                errors.append("analysis registry schema is unsupported")
            if registry.get("schema_version") != 1:
                errors.append("analysis registry version is unsupported")
            analyses = registry.get("analyses")
            if not isinstance(analyses, list):
                errors.append("analysis registry analyses must be a list")
            else:
                ids = [
                    entry.get("analysis_id")
                    for entry in analyses
                    if isinstance(entry, dict)
                ]
                if len(ids) != len(analyses) or any(not isinstance(value, str) or not value.strip() for value in ids):
                    errors.append("analysis registry entries require analysis_id")
                elif len(ids) != len(set(ids)):
                    errors.append("analysis registry analysis_id values must be unique")
                for entry in analyses:
                    if not isinstance(entry, dict):
                        continue
                    if entry.get("adoption_status") != "USER_ADOPTED":
                        errors.append("analysis registry contains an unadopted entry")
                    if entry.get("integrity_version") == 1:
                        from analysis_registry import validate_formal_reference
                        try:
                            if not isinstance(entry.get("formal_output_ref"), dict):
                                raise ValueError("formal_output_ref required")
                            validate_formal_reference(entry, project_root)
                        except (OSError, ValueError, TypeError) as exc:
                            errors.append(f"analysis registry adopted result integrity failure: {exc}")
                    sources = entry.get("sources")
                    if not isinstance(sources, list):
                        errors.append("analysis registry entry sources must be a list")
                        continue
                    authoritative = [
                        source
                        for source in sources
                        if isinstance(source, dict)
                        and source.get("role") == "AUTHORITATIVE"
                    ]
                    verification = [
                        source
                        for source in sources
                        if isinstance(source, dict)
                        and source.get("role") == "VERIFICATION"
                    ]
                    if len(authoritative) != 1:
                        errors.append(
                            "analysis registry entry requires exactly one AUTHORITATIVE source"
                        )
                    if len(verification) > 1:
                        errors.append(
                            "analysis registry entry allows at most one VERIFICATION source"
                        )

    body_budget = state.get("body_budget")
    if not isinstance(body_budget, dict):
        errors.append("body_budget must be an object")
    else:
        status = body_budget.get("status")
        if status not in {"UNSET", "WITHIN_LIMIT", "COMPRESSION_REQUIRED"}:
            errors.append("body_budget status is unsupported")
        values = (
            body_budget.get("limit"),
            body_budget.get("unit"),
            body_budget.get("counting_scope"),
            body_budget.get("current"),
        )
        if status == "UNSET" and any(value is not None for value in values):
            errors.append("an UNSET body_budget cannot contain configured values")
        if status != "UNSET":
            limit, unit, counting_scope, current = values
            if not isinstance(limit, int) or limit < 0:
                errors.append("body_budget limit must be a non-negative integer")
            if not isinstance(current, int) or current < 0:
                errors.append("body_budget current must be a non-negative integer")
            if not isinstance(unit, str) or not unit:
                errors.append("body_budget unit is required")
            if not isinstance(counting_scope, str) or not counting_scope:
                errors.append("body_budget counting_scope is required")

    candidate_ids = state.get("issued_candidate_ids")
    if not isinstance(candidate_ids, list):
        errors.append("issued_candidate_ids must be a list")
    else:
        if len(candidate_ids) != len(set(candidate_ids)):
            errors.append("issued_candidate_ids must not contain duplicates")
        if any(
            not isinstance(candidate_id, str)
            or len(candidate_id) != 5
            or not candidate_id.isdigit()
            for candidate_id in candidate_ids
        ):
            errors.append("issued_candidate_ids must contain only five-digit strings")

    errors.extend(validate_revision_locations(state, project_root))
    return errors


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_root = Path(args.project_root).expanduser().resolve()
    state_path = project_root / ".psychology-paper" / "PROJECT.md"
    try:
        rules = load_state_rules(RULE_PATH)
        state, _ = extract_json_frontmatter(state_path)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    errors = validate_state(state, project_root)
    violations = evaluate_rules(
        state,
        rules,
        component="project-validator",
        source_path=RULE_PATH.resolve(),
    )
    for violation in violations:
        errors.append(
            f"{violation.rule_id}: {violation.message} [source: {violation.source_path}]"
        )

    if errors:
        for error in errors:
            print(error)
        return 1
    optional = state.get("optional_state_files", {})
    if isinstance(optional, dict) and optional.get("analysis_registry"):
        registry, _ = extract_json_frontmatter(_absolute_or_project_path(optional["analysis_registry"], project_root))
        if any(isinstance(e, dict) and e.get("integrity_version") != 1 for e in registry.get("analyses", [])):
            print("Historical registry entries: LEGACY_UNVERIFIED (read-only; integrity not established)")
    print("Project state valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
