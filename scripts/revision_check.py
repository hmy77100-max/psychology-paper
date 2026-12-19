"""Check and save review versions, record author decisions, and export confirmed copies.

These checks bind source files or the supplied standalone passage. They do not
judge scientific truth, infer approval from words, or overwrite the source manuscript.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape
import zipfile

from candidate_ids import allocate_candidate_id, numbered_txts, standalone_suffix
from project_state import extract_json_frontmatter, evaluate_rules, load_state_rules
from validate_project import validate_state, validate_revision_locations, RULE_PATH
from workflow_guards import calculate_body_budget

LABELS = {
    "chinese": ("中文原文", "修改后中文", "必要说明"),
    "english": ("Original English", "Revised English", "Chinese Translation"),
    "chinese-to-english": ("中文原文", "修改后英文", "中文回译"),
}
LATE = {"abstract", "keywords", "title"}
ACCEPTED = {"APPROVED", "RETAINED"}
UNKNOWN = {"", "unknown", "unresolved", "unset", "待确认"}


def resolve(raw, root):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("A declared file path is required")
    p = Path(raw).expanduser()
    return (p if p.is_absolute() else root / p).resolve()


def snapshot(ref, root):
    if not isinstance(ref, dict):
        raise ValueError("A file reference with path and sha256 is required")
    data = resolve(ref.get("path"), root).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if ref.get("sha256") != digest:
        raise ValueError("File version changed: " + str(ref.get("path")))
    return data, digest


def text_of(data):
    return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def count_text(text, unit):
    if unit == "words":
        return len(text.split())
    if unit == "characters":
        return sum(not c.isspace() for c in text)
    raise ValueError("Supported units are words or characters; record the counting convention")


def candidate_parts(record, root):
    data, _ = snapshot(record["artifact"], root)
    return _parse_candidate(data, record.get("mode"))


def _parse_candidate(data, mode):
    if mode not in LABELS:
        raise ValueError("Unsupported candidate language mode")
    observed, parts = _candidate_sections(data)
    if observed != mode:
        raise ValueError("Candidate headings do not match the declared language mode")
    return parts


def _candidate_sections(data):
    text = text_of(data).strip()
    # Plain TXT headings are stable and also let authors edit with any editor.
    all_labels = set(x for group in LABELS.values() for x in group)
    heading = re.compile(r"^(?:#{1,3} )?(" + "|".join(re.escape(x) for x in sorted(all_labels)) + r")\s*$", re.M)
    matches = list(heading.finditer(text))
    headings = tuple(m.group(1) for m in matches)
    mode = next((key for key, labels in LABELS.items() if labels == headings), None)
    if mode is None:
        raise ValueError("Candidate must contain the three required headings once, in order")
    parts = [text[m.end():matches[i + 1].start() if i < 2 else len(text)].strip()
             for i, m in enumerate(matches)]
    if any(not p for p in parts):
        raise ValueError("All three candidate parts must be non-empty")
    return mode, parts


def unit_source(record, root):
    _, source_hash = snapshot(record["source"], root)
    extraction = record["extraction"]
    data, _ = snapshot(extraction, root)
    if extraction.get("source_sha256") != source_hash:
        raise ValueError("Extraction is not bound to the current authoritative source")
    text = text_of(data)
    unit = record["unit"]
    if not all(isinstance(unit.get(k), str) and unit[k].strip() for k in ("id", "section", "function", "closure")):
        raise ValueError("Logical unit needs id, section, function and closure rationale")
    return passage_at_spans(text, unit.get("spans"))


def passage_at_spans(text, spans):
    if not isinstance(spans, list) or not spans:
        raise ValueError("Exact source spans are required")
    previous = 0
    parts = []
    for span in spans:
        if (not isinstance(span, list) or len(span) != 2 or
                any(type(n) is not int for n in span)):
            raise ValueError("Source spans require two integer offsets")
        start, end = span
        if not 0 <= previous <= start < end <= len(text):
            raise ValueError("Source spans must be ordered, non-overlapping and within extraction")
        previous = end
        parts.append(text[start:end])
    return "\n\n".join(parts).strip()


class EvidenceRequired(ValueError):
    def __init__(self, errors, report=None):
        self.report = report or {}
        super().__init__("; ".join(errors))
        self.errors = errors

    def result(self):
        # Return the actual module to a caller that went straight to candidate
        # delivery. No second routing decision or loader receipt is required.
        from load_skill_resources import load_skill_resources, render_text, ResourceResolutionError
        errors = list(self.errors)
        try:
            support = render_text(load_skill_resources(
                skill="manuscript-writing", selectors=["conditional_loads.literature_support"]))
        except ResourceResolutionError as exc:
            errors.append(str(exc))
            support = ""
        return {"status": "LITERATURE_SUPPORT_REQUIRED", "errors": errors,
                "literature_support": support, "read_only": True, "scientific_verification": False, **self.report}


def _check_delivery(record, parts, planned, root):
    from review_evidence import check_candidate

    if str(record.get("language_entry", "")).startswith("confirmed-polish:") and "evidence_review" not in record:
        try:
            if planned is not None:
                location = planned["candidate_location"]
                path = _batch_path(root, location["path"])
                if location["heading"] != LABELS[record["mode"]][1]:
                    raise ValueError("Different language")
            else:
                path, _ = _standalone_path(root, record)
            if (path != _batch_path(root, record["batch_path"]) or
                    hashlib.sha256(path.read_bytes()).hexdigest() != record.get("expected_sha256")):
                raise ValueError("Different batch")
        except (ValueError, OSError, KeyError, TypeError):
            raise EvidenceRequired(["Polish only the current confirmed batch. Reopen its latest TXT."])

    # Keep translation and evidence comments separate without adding a fourth heading.
    notes = parts[2] if record["mode"] == "chinese" else parts[2].partition("\n\n")[2]
    checked_items, report = set(), {}
    errors = check_candidate(record, original=parts[0], revised=parts[1], notes=notes,
                             planned=planned, project_root=root, checked_items=checked_items, report=report)
    if errors:
        raise EvidenceRequired(errors, report)
    return checked_items, report


def _has_project(root):
    # A missing, inaccessible or redirected PROJECT.md inside an existing
    # state directory must never switch delivery to standalone mode.
    try:
        (root / ".psychology-paper").lstat()
    except FileNotFoundError:
        return False
    if not _review_location(root, "PROJECT.md").is_file():
        raise ValueError("Incomplete project: missing .psychology-paper/PROJECT.md")
    return True


def _candidate_project(root):
    state = load_project(root)
    errors = validate_state(state, root)
    if errors:
        raise ValueError("; ".join(errors))
    return state


def _validate_delivery(record, root):
    root = Path(root).resolve()
    if "units" in record or "new_batch" in record:
        *_, checked = _mapped_batch(root, _candidate_project(root), record)
        return checked[1]
    record, _, parts = _candidate_input(root, record)
    planned = _candidate_unit(root, _candidate_project(root), record) if _has_project(root) else None
    _, report = _check_delivery(record, parts, planned, root)
    return report


def validate_candidate(record, root):
    try:
        _validate_delivery(record, root)
    except EvidenceRequired as exc:
        return exc.errors
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
        return [str(exc)]
    return []


def _existing_candidate_errors(record, root):
    """Advancing or declining an existing draft creates no new evidence claim."""
    try:
        if candidate_parts(record, root)[0] != unit_source(record, root):
            return ["Original passage does not exactly match the full logical unit"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return [str(exc)]
    return []


def load_project(root):
    return extract_json_frontmatter(root / ".psychology-paper" / "PROJECT.md")[0]


def _local_scope(state):
    return state.get("mode") == "local-edit" or (
        not state.get("mode") and state.get("current_stage") == "INTAKE" and
        any(u.get("inherited_local") for u in state["revision"]["units"]))


def _local_without_budget(state):
    return _local_scope(state) and state["body_budget"].get("status") == "UNSET"


def preflight(root, *, for_decision=False):
    """Read standard state, approved profile, authority and counted baseline."""
    errors = []
    try:
        root = Path(root).expanduser().resolve()
        state = load_project(root)
        errors.extend(validate_state(state, root))
        errors.extend(v.message for v in evaluate_rules(state, load_state_rules(RULE_PATH),
                      component="project-validator", source_path=RULE_PATH))
        flow = state.get("revision", {})
        units = flow.get("units", [])
        if not isinstance(units, list) or not units or any(not isinstance(u, dict) or not u.get("id") or not u.get("section") for u in units):
            errors.append("A non-empty logical-unit plan with IDs and sections is required")
        elif len({u["id"] for u in units}) != len(units):
            errors.append("Logical-unit IDs must be unique")
        if type(flow.get("content_revision")) is not int or flow["content_revision"] < 0:
            errors.append("A non-negative content revision is required")
        source = {"path": state["authoritative_manuscript"], "sha256": state.get("source_sha256")}
        _, digest = snapshot(source, root)
        if for_decision and _local_without_budget(state):
            return errors
        journal = state.get("journal", {})
        if journal.get("status") != "USER_CONFIRMED":
            errors.append("Target journal is not confirmed")
        profile, _ = extract_json_frontmatter(resolve(state["optional_state_files"].get("journal_profile"), root))
        if profile.get("status") != "approved" or profile.get("journal_name") != journal.get("name"):
            errors.append("An approved matching journal profile is required")
        budget = state["body_budget"]
        rule = profile.get("body_budget", {})
        for key in ("limit", "unit", "counting_scope"):
            value = budget.get(key)
            if value != rule.get(key) or str(value).lower() in UNKNOWN or value is None:
                errors.append("Journal budget mismatch or unknown: " + key)
        if not rule.get("source_url") or not rule.get("verified_on"):
            errors.append("Journal budget needs its source and verification date")
        baseline = budget.get("baseline", {})
        data, _ = snapshot(baseline, root)
        if baseline.get("source_sha256") != digest or baseline.get("adoption_status") != "USER_ADOPTED":
            errors.append("Counted baseline must be adopted and bound to the authoritative source")
        if budget.get("baseline_status") != "CURRENT":
            errors.append("Refresh the approved mainline baseline before another candidate")
        if count_text(text_of(data), budget["unit"]) != budget.get("current"):
            errors.append("Current count does not match the actual counted baseline")
        framing = state.get("framing", {})
        if framing.get("status") != "AUTHOR_CONFIRMED" or not framing.get("statement") or not framing.get("author_response"):
            errors.append("Author's working contribution/outline direction is not confirmed")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
        errors.append(str(exc))
    return errors


def check_stage(state, section, explicit_override=""):
    """Return order/synchronization notes, never a compulsory writing sequence.

    Source, candidate and adoption checks remain separate blocking checks.
    An author's draft order does not approve other units or mark them current.
    """
    if explicit_override:
        return []  # retain the existing explicit author-order interface
    if section not in {"abstract", "keywords"}:
        return []
    flow = state.get("revision", {})
    units = flow.get("units", [])
    body = [u for u in units if u.get("section") not in LATE]
    current = state.get("source_sha256")
    if not body or any(u.get("status") not in ACCEPTED or u.get("source_sha256") != current for u in body):
        return ["Body units remain pending or refer to an older source. Follow the author's writing order; reconcile the summary when those units change."]
    if section == "keywords":
        abstracts = [u for u in units if u.get("section") == "abstract"]
        if not abstracts or any(u.get("status") not in ACCEPTED or
            u.get("body_revision") != flow.get("content_revision") or u.get("source_sha256") != current for u in abstracts):
            return ["The abstract is pending or not synchronized to the current body. Keywords may be drafted now and checked again when the abstract changes."]
    return []


def _approval_reference(record):
    binding = {"mode": record["mode"]}
    for name in ("source", "extraction", "artifact"):
        binding[name] = {key: record[name][key] for key in ("path", "sha256")}
    binding["extraction"]["source_sha256"] = record["extraction"]["source_sha256"]
    binding["unit"] = {key: copy.deepcopy(record["unit"][key])
                       for key in ("id", "section", "function", "closure", "spans")}
    return binding


def _nonadoption(state, record, intent, utterance, root):
    result = {"status": "REVISION_REQUIRED" if intent == "PARTIAL" else intent,
              "errors": [], "proposed_state": state}
    if intent == "ADVANCE_ONLY":
        errors = _existing_candidate_errors(record, root)
        return {"status": "INVALID_CANDIDATE", "errors": errors} if errors else result

    # A decision about a different draft cannot withdraw a previous version.
    # An exact withdrawal keeps the earlier response and binding for the record.
    unit_id = record.get("unit", {}).get("id")
    matches = [u for u in state.get("revision", {}).get("units", []) if u.get("id") == unit_id]
    if len(matches) == 1:
        target = matches[0]
        if target.get("candidate_location"):
            errors = _existing_candidate_errors(record, root)
            if errors:
                return {"status": "INVALID_CANDIDATE", "errors": errors}
            _check_live_decision(root, state, target, record)
            target.pop("live_choice", None)
            target.update(status="PENDING", last_review={"intent": intent, "author_response": utterance})
            return result
        if (target.get("status") in ACCEPTED and target.get("approved_artifact_sha256")
                and target["approved_artifact_sha256"] == record.get("artifact", {}).get("sha256")
                and target.get("source_sha256") == state.get("source_sha256") == record.get("source", {}).get("sha256")
                and resolve(record["source"]["path"], root) == resolve(state["authoritative_manuscript"], root)):
            reference = _approval_reference(record)
            previous = target.get("approval_binding")
            if previous is not None:
                if any(previous.get(key) != value for key, value in reference.items()):
                    raise ValueError("Decision scope differs from the approved version")
            elif any(target.get(key) != value for key, value in reference["unit"].items()):
                raise ValueError("Decision scope differs from the previously recorded unit")
            was_counted_change = target["status"] == "APPROVED" and target.get("counted_in_budget", target["section"] not in LATE)
            target.update(status="PENDING", body_revision=None, last_review={
                "intent": intent, "author_response": utterance, "artifact_sha256": target["approved_artifact_sha256"],
                "previous_author_response": target.get("author_response"), "previous_binding": previous})
            if was_counted_change and not _local_without_budget(state):
                state["body_budget"]["baseline_status"] = "REFRESH_REQUIRED"
    return result


def _capture_original_layout(state, chosen, root):
    revision = state["revision"]
    source_hash = state["source_sha256"]
    source_path = state["authoritative_manuscript"]
    baseline = state["body_budget"].get("baseline") or {}
    if ("merge_base" in revision or baseline.get("sha256") != source_hash
            or Path(source_path).suffix.lower() not in {".txt", ".md", ".markdown"}):
        return
    data, _ = snapshot({"path": source_path, "sha256": source_hash}, root)
    length = len(text_of(data))
    coordinates = {}
    for unit in revision["units"]:
        selected = chosen.get(unit["id"])
        from_source = selected is not None and selected[1]["extraction"]["sha256"] == source_hash
        if not from_source and not unit.get("counted_in_budget", unit["section"] not in LATE):
            continue
        spans = unit.get("spans")
        if not isinstance(spans, list) or not spans:
            continue
        if all(isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span)
               and 0 <= span[0] < span[1] <= length for span in spans):
            if all(left[1] <= right[0] for left, right in zip(spans, spans[1:])):
                coordinates[unit["id"]] = copy.deepcopy(spans)
    revision["merge_base"] = {"scope": "whole", "path": source_path, "sha256": source_hash,
                              "source_sha256": source_hash, "unit_spans": coordinates}


def _legacy_scope_matches(state, binding, root):
    # Older states stored the candidate digest and the author's words, but
    # their unit offsets could be refreshed in place with the counted baseline.
    unit = binding["unit"]
    digest = binding["extraction"]["sha256"]
    layout = state["revision"].get("merge_base") or {}
    if (layout.get("scope") == "whole" and layout.get("source_sha256") == state["source_sha256"]
            and layout.get("sha256") == digest and layout.get("unit_spans", {}).get(unit["id"]) == unit["spans"]):
        return True
    if digest != state["source_sha256"]:
        return False
    data, _ = snapshot(binding["extraction"], root)
    text = text_of(data)
    for start, end in unit["spans"]:
        passage = text[start:end]
        if text.find(passage) != start or text.rfind(passage) != start:
            return False
    return True


def propose_decision(root, record, intent, utterance, explicit_override=""):
    """Check all choices in one author reply against the same project state."""
    if not isinstance(utterance, str) or not utterance.strip():
        return {"status": "INVALID", "errors": ["Author's actual response is required"]}
    statuses = {"APPROVE_CURRENT": "APPROVED", "RETAIN_CURRENT": "RETAINED"}
    try:
        state = load_project(root)
        if intent in {"PARTIAL", "REJECT", "DEFER", "ADVANCE_ONLY"}:
            return _nonadoption(state, record, intent, utterance, root)
        decisions = record.get("decisions") if intent == "BATCH" else [{"intent": intent, "record": record}]
        if not isinstance(decisions, list) or not decisions:
            raise ValueError("A batch must contain the author's individual choices")
        units = state["revision"]["units"]
        budget = state["body_budget"]
        local_without_budget = _local_without_budget(state)
        chosen = {}
        live_choices = {}
        ranges = {}
        fresh_sections = set()
        changed_sections = set()
        replaced = revised_count = 0
        counted_approval = False
        for item in decisions:
            choice = item["intent"]
            if choice not in statuses:
                raise ValueError("Map each choice to approval or retention of the indicated version")
            candidate = item["record"]
            try:
                binding = _approval_reference(candidate)
                parts = candidate_parts(candidate, root)
                original, revised, _ = parts
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                return {"status": "INVALID_CANDIDATE", "errors": [str(exc)]}
            unit = binding["unit"]
            unit_id = unit["id"]
            matches = [u for u in units if u.get("id") == unit_id]
            if len(matches) != 1 or unit_id in chosen or unit_id in live_choices:
                raise ValueError("Each choice must name one distinct planned logical unit")
            target = matches[0]
            if target.get("candidate_location"):
                _check_live_decision(root, state, target, candidate)
                if original != unit_source(candidate, root):
                    raise ValueError("The decision must refer to this batch and its original passage")
                live_choices[unit_id] = choice
                continue
            source = binding["source"]
            if (source["sha256"] != state.get("source_sha256") or
                    resolve(source["path"], root) != resolve(state["authoritative_manuscript"], root)):
                return {"status": "PREFLIGHT_REQUIRED", "errors": ["Candidate source differs from project authority"]}
            text = revised if choice == "APPROVE_CURRENT" else original
            binding["text_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            existing = (target.get("approved_artifact_sha256") == binding["artifact"]["sha256"]
                        and target.get("source_sha256") == source["sha256"] and target.get("status") == statuses[choice])
            previous = target.get("approval_binding")
            if existing and previous is not None and previous != binding:
                raise ValueError("Previously accepted version differs in scope, file reference or selected text")
            has_response = isinstance(target.get("author_response"), str) and bool(target["author_response"].strip())
            if existing and previous is not None and not has_response:
                raise ValueError("The earlier decision has no recorded author response")
            try:
                if existing and previous == binding:
                    # The counted extraction may already have been refreshed.
                    snapshot(source, root)
                elif unit_source(candidate, root) != original:
                    raise ValueError("Original passage does not exactly match the full logical unit")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                return {"status": "INVALID_CANDIDATE", "errors": [str(exc)]}
            if existing and previous is None:
                # Without evidence of the historical scope, this explicit reply
                # is a new decision and must pass today's baseline and budget.
                existing = has_response and _legacy_scope_matches(state, binding, root)
            if not existing or previous is None:
                if any(target.get(key) != value for key, value in unit.items()):
                    raise ValueError("Candidate range or function differs from the planned unit")
                if not existing and choice == "APPROVE_CURRENT":
                    _check_delivery(candidate, parts, target, root)
                counted = not local_without_budget and target.get("counted_in_budget", unit["section"] not in LATE)
                if not existing and counted and binding["extraction"]["sha256"] != budget["baseline"]["sha256"]:
                    return {"status": "PREFLIGHT_REQUIRED", "errors": ["Counted candidate must be extracted from the current adopted baseline"]}
                if not existing:
                    fresh_sections.add(unit["section"])
                    if choice == "APPROVE_CURRENT":
                        if original != revised:
                            changed_sections.add(unit["section"])
                        if counted:
                            counted_approval = True
                            replaced += count_text(original, budget["unit"])
                            revised_count += count_text(revised, budget["unit"])
            ranges.setdefault(binding["extraction"]["sha256"], []).extend(unit["spans"])
            chosen[unit_id] = (statuses[choice], binding, existing)

        for spans in ranges.values():
            ordered = sorted(spans)
            if any(first[1] > second[0] for first, second in zip(ordered, ordered[1:])):
                raise ValueError("Selected units overlap within the same extraction")
        if fresh_sections:
            errors = preflight(root, for_decision=True)
            if errors:
                return {"status": "PREFLIGHT_REQUIRED", "errors": errors}
            if load_project(root) != state:
                raise ValueError("Project decisions changed during validation; read the current project again")
        if counted_approval:
            projection = calculate_body_budget(limit=budget["limit"], current=budget["current"],
                replaced=replaced, candidate=revised_count, unit=budget["unit"])
            if not projection.candidate_allowed:
                return {"status": "COMPRESSION_REQUIRED", "errors": ["Candidate expands an over-limit manuscript"]}
            budget.update(current=projection.projected, status=projection.status, baseline_status="REFRESH_REQUIRED")
        notes = [note for section in dict.fromkeys(value[1]["unit"]["section"] for value in chosen.values())
                 for note in check_stage(state, section, explicit_override)]
        revision = state["revision"]
        invalidated = set()
        if changed_sections - LATE:
            revision["content_revision"] += 1
            invalidated.update(("abstract", "keywords"))
        if "abstract" in changed_sections:
            invalidated.add("keywords")
        backfilled = False
        for target in units:
            if target["id"] in live_choices:
                target.pop("last_review", None)
                target.update(status=statuses[live_choices[target["id"]]], author_response=utterance,
                              source_sha256=state["source_sha256"], live_choice=True)
                continue
            if target["id"] not in chosen:
                if target["section"] in invalidated:
                    target.update(status="PENDING", body_revision=None)
                continue
            status, binding, existing = chosen[target["id"]]
            if existing and target.get("approval_binding") is None:
                target["approval_binding"] = binding
                backfilled = True
            if not existing or target["section"] in invalidated:
                target.update(status=status, approval_binding=binding, source_sha256=state["source_sha256"],
                    approved_artifact_sha256=binding["artifact"]["sha256"], author_response=utterance,
                    author_stage_request=explicit_override, body_revision=revision["content_revision"])
        accepted = [uid for uid, choice in live_choices.items() if choice == "APPROVE_CURRENT"]
        accepted.extend(uid for uid, (status, _, existing) in chosen.items() if status == "APPROVED" and not existing)
        offer = {"offer_polish_for": accepted} if accepted else {}
        if not fresh_sections and not backfilled and live_choices:
            return {"status": "BATCH_LOCATED", "errors": [], "proposed_state": state, "write_allowed": False, **offer}
        if not fresh_sections and not backfilled:
            return {"status": "ALREADY_APPROVED", "errors": [], "proposed_state": state}
        _capture_original_layout(state, chosen, root)
        return {"status": "PROPOSED", "errors": [], "stage_notes": list(dict.fromkeys(notes)), "proposed_state": state, **offer,
                "write_allowed": False, "scientific_verification": False}
    except EvidenceRequired as exc:
        return exc.result()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError) as exc:
        return {"status": "INVALID", "errors": [str(exc)]}


def _review_location(root, name):
    """Resolve only ordinary entries inside the project's existing state directory."""
    directory = Path(root).resolve() / ".psychology-paper"
    path = directory / name
    if not directory.is_dir() or directory.resolve() != directory or path.is_symlink() or path.resolve() != path:
        raise ValueError("Review records must be ordinary files in this project's .psychology-paper directory")
    return path


@contextmanager
def _review_lock(lock):
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError("Another PP operation is updating this workspace") from exc
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


@contextmanager
def _review_state_write(root):
    """Serialize PP writers and keep the original Markdown bytes surrounding the JSON payload."""
    from analysis_registry import Conflict, atomic_write

    # Shared with the analysis registry's PROJECT.md writer.
    with _review_lock(_review_location(root, "analysis.lock")):
        path = _review_location(root, "PROJECT.md")
        original = path.read_bytes()
        header = re.match(rb"---(\r\n|\n|\r)(.*?)(?:\r\n|\n|\r)---(?:\r\n|\n|\r)", original, re.S)
        if not header:
            raise ValueError("Missing or incomplete project JSON frontmatter")

        def commit(state):
            payload = json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
            start, end = header.span(2)
            updated = original[:start] + payload.replace(b"\n", header[1]) + original[end:]
            try:
                atomic_write(path, updated.decode("utf-8"), original)
            except Conflict as exc:
                raise ValueError("Project changed during review; the decision was not saved") from exc

        yield commit


def _candidate_input(root, record):
    pasted = "source_text" in record
    if pasted:
        if _has_project(root):
            raise ValueError("Use the registered manuscript and unit in an existing project")
        if "display_text" not in record or any(k in record for k in ("source", "extraction", "unit", "artifact")):
            raise ValueError("Pair source_text with display_text alone, without file or unit references")
        if not isinstance(record["source_text"], str) or not record["source_text"].strip():
            raise ValueError("source_text must contain the full pasted passage")
        record = {**record, "source_text": text_of(record["source_text"].encode("utf-8")).strip()}
    if ("artifact" in record) == ("display_text" in record):
        raise ValueError("Supply exactly one candidate file or its complete display_text")
    if "display_text" in record:
        if not isinstance(record["display_text"], str):
            raise ValueError("display_text must be a string")
        data = record["display_text"].encode("utf-8")
    else:
        data, _ = snapshot(record["artifact"], root)
    if pasted and "mode" not in record:
        record["mode"], parts = _candidate_sections(data)
    else:
        parts = _parse_candidate(data, record.get("mode"))
    original = record["source_text"] if pasted else unit_source(record, root)
    if original != parts[0]:
        raise ValueError("The displayed original differs from the registered passage")
    return record, data, parts


def _candidate_unit(root, state, record):
    root = Path(root).resolve()
    source = state["authoritative_manuscript"]
    if (resolve(state["project_root"], root) != root or resolve(source, root) != resolve(record["source"]["path"], root)
            or state["source_sha256"] != record["source"]["sha256"]):
        raise ValueError("The candidate belongs to a different project or source version")
    snapshot(record["source"], root)
    unit = {k: record["unit"][k] for k in ("id", "section", "function", "closure", "spans")}
    units = state["revision"]["units"]
    matches = [u for u in units if u["id"] == unit["id"]]
    if not matches:
        inherited = [u for u in units if u.get("inherited_local") and u["spans"] == unit["spans"]]
        if len(inherited) == 1:
            return inherited[0]
    if not matches and _local_scope(state):
        units.append({**unit, "status": "PENDING"})
        return units[-1]
    if (len(matches) != 1 or matches[0].get("spans") != unit["spans"] or
            (not matches[0].get("inherited_local") and any(matches[0].get(k) != v for k, v in unit.items()))):
        raise ValueError("The reviewed unit does not match the project's manuscript plan")
    return matches[0]


def _batch_path(root, raw):
    root = Path(root).resolve()
    path = resolve(raw, root)
    requested = root / raw
    if (not path.is_relative_to(root) or path.is_relative_to(root / ".psychology-paper")
            or path.suffix.lower() != ".txt" or ".." in requested.parts):
        raise ValueError("Choose an ordinary project TXT for this editable batch")
    # Windows may spell the same directory with either its long or 8.3 name.
    # Walk the supplied path to the actual root, rejecting redirecting links.
    root_stat = root.stat()
    for part in (requested, *requested.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (os.name == "nt" and
                getattr(info, "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT):
            break
        if os.path.samestat(info, root_stat):
            return path
    raise ValueError("Choose an ordinary project TXT for this editable batch")


def confirmed_batch_version(root, raw):
    """Identify a saved batch. The file alone says nothing about author consent."""
    path = _batch_path(root, raw)
    data = path.read_bytes()
    mode, parts = _candidate_sections(data)
    if _has_project(root):
        units = _candidate_project(root)["revision"]["units"]
        matches = [unit for unit in units if unit.get("candidate_location")
                   and _batch_path(root, unit["candidate_location"]["path"]) == path]
        if (not matches or any(u.get("status") == "RETAINED" or u.get("last_review")
                or u["candidate_location"]["heading"] != LABELS[mode][1] for u in matches)):
            raise ValueError("No current batch at that location")
        for unit in matches:
            _located_parts(parts, unit["candidate_location"])
    elif not re.fullmatch(r"[0-9]{5}-candidate-[a-f0-9]{16}\.txt", path.name):
        raise ValueError("Use the saved standalone batch")
    return path.relative_to(root).as_posix(), hashlib.sha256(data).hexdigest()


def _blocks(text, total, anchors=None):
    """Select complete paragraphs or named sections, never mutable character offsets."""
    if anchors:
        lines = text.splitlines()
        positions = [i for i, line in enumerate(lines) if line.strip() in anchors]
        if ([lines[i].strip() for i in positions] != anchors or not positions or positions[0] != 0):
            raise ValueError("Check missing, duplicate or reordered headings: " + ", ".join(anchors))
        blocks = ["\n".join(lines[a + 1:b]).strip()
                  for a, b in zip(positions, positions[1:] + [len(lines)])]
    elif total == 1:
        return [text]
    else:
        blocks = re.split(r"\n[ \t]*\n+", text)
    if len(blocks) != total or any(not item.strip() for item in blocks):
        raise ValueError(f"Expected {total} distinct passages; check the paragraph boundaries")
    return blocks


def _located_parts(parts, location):
    count, anchors = location.get("total", 1), location.get("anchors")
    index = location.get("part", 1) - 1
    before, after = (_blocks(t, count, anchors)[index] for t in parts[:2])
    if "prior_sha256" in location and hashlib.sha256(before.encode()).hexdigest() != location["prior_sha256"]:
        raise ValueError("The reviewed starting passage changed")
    return before, after, parts[2]


def _live_candidate_parts(root, unit, location=None, cache=None):
    location = location or unit["candidate_location"]
    try:
        path = _batch_path(root, location["path"])
        mode = next((k for k, labels in LABELS.items() if labels[1] == location["heading"]), None)
        cache = {} if cache is None else cache
        if (path, mode) not in cache:
            cache[path, mode] = _parse_candidate(path.read_bytes(), mode)
        return _located_parts(cache[path, mode], location)
    except (OSError, ValueError, IndexError) as exc:
        raise ValueError(f"{unit['id']} ({location['path']}): {exc}") from exc


def _check_live_decision(root, state, unit, record):
    _candidate_unit(root, state, record)
    location = unit["candidate_location"]
    if (resolve(record["artifact"]["path"], root) != _batch_path(root, location["path"])
            or LABELS[record["mode"]][1] != location["heading"]):
        raise ValueError("The decision refers to a different batch TXT")


def _standalone_path(root, record):
    """Recover a batch from its filename without a second copy or a registry."""
    if "source_text" in record:
        identity = ["source_text", record["source_text"]]
        protected = ()
    else:
        source = record["source"]
        protected = (resolve(source["path"], root), resolve(record["extraction"]["path"], root))
        identity = [os.path.normcase(str(protected[0])), source["sha256"], record["unit"]["spans"]]
    suffix = standalone_suffix(identity)
    used, matches = [], []
    for number, entry in numbered_txts(root):
        used.append(number)
        if entry.name[5:] == suffix:
            matches.append(number)
    if len(matches) > 1 or (matches and used.count(matches[0]) > 1):
        raise ValueError("Ambiguous batch TXT or candidate number")
    number, previous = allocate_candidate_id(used=used, revision_of=matches[0] if matches else None)
    path = _batch_path(root, number + suffix)
    if (record.get("candidate_id", number) != number or
            ("batch_path" in record and _batch_path(root, record["batch_path"]) != path)):
        raise ValueError("Use the numbered TXT for this source and passage")
    if path in protected:
        raise ValueError("An editable candidate cannot replace a source or its extraction")
    return path, previous


def _write_candidate(path, data, record, previous, *, standalone_original=None):
    from analysis_registry import Conflict, atomic_write

    current = path.read_bytes() if path.exists() else None
    if current is None and (previous or record.get("expected_sha256") is not None):
        raise ValueError("The expected batch TXT is missing")
    if current == data:
        return
    if current is not None:
        if not previous or hashlib.sha256(current).hexdigest() != record.get("expected_sha256"):
            raise ValueError("Read the current batch file before updating it; it may contain author edits")
        if standalone_original is not None and _parse_candidate(current, record["mode"])[0] != standalone_original:
            raise ValueError("The current TXT belongs to a different passage")
    try:
        atomic_write(path, data.decode("utf-8"), current)
    except (Conflict, FileExistsError) as exc:
        raise ValueError("The batch file changed while saving; reopen it before editing") from exc


def _saved_candidate(path, data, unit_id, location, record, root, original, checked):
    from review_evidence import passage_papers, reading_coverage
    saved = path.read_bytes()
    if saved != data:
        raise ValueError("The batch TXT was changed while the candidate was being delivered")
    checked_items, report = checked
    if checked_items:
        passage_papers(root, original, polished_batch=True, completed=checked_items)
    return {"status": "CANDIDATE_SAVED", "unit": unit_id, **location, **report,
            "reading_coverage": reading_coverage(record),
            "sha256": hashlib.sha256(saved).hexdigest(), "display_text": saved.decode("utf-8"), "errors": []}


def _next_path(root, state, record, section):
    used = set(state["issued_candidate_ids"])
    entries = numbered_txts(root)
    occupied = {number for number, _ in entries}
    requested = record.get("candidate_id")
    if requested in occupied:
        matches = [p for number, p in entries if number == requested]
        if requested in used and len(matches) == 1 and "display_text" in record:
            existing = _batch_path(root, matches[0].name)
            if text_of(existing.read_bytes()) == text_of(record["display_text"].encode("utf-8")):
                return existing
        raise ValueError("The candidate number belongs to an existing file. Use its registered location.")
    number, _ = allocate_candidate_id(used=list(used | occupied),
                                      revision_of=requested if requested in used else None)
    if requested is not None and requested != number:
        raise ValueError("The supplied candidate ID has not been issued")
    name = re.sub(r"[^\w-]+", "-", section).strip("-") or "candidate"
    return _batch_path(root, f"{number}-{name}.txt")


def _register_number(root, state, path):
    numbered = re.match(r"^([0-9]{5})(?![0-9])", path.stem)
    if not numbered:
        return
    number = numbered[1]
    taken = [other for key, other in numbered_txts(root) if key == number]
    taken.extend(_batch_path(root, unit[key]["path"]) for unit in state["revision"]["units"]
                 for key in ("candidate_location", "review_location") if key in unit
                 and re.match(number + r"(?![0-9])", Path(unit[key]["path"]).stem))
    if any(other != path for other in taken):
        raise ValueError("The candidate file or number belongs to a different batch")
    if number not in state["issued_candidate_ids"]:
        state["issued_candidate_ids"].append(number)


def _base_text(root, state):
    source = {"path": state["authoritative_manuscript"], "sha256": state["source_sha256"]}
    data, digest = snapshot(source, root)
    layout = state["revision"].get("merge_base", {})
    if layout and (layout.get("scope") != "whole" or layout.get("source_sha256") != digest):
        raise ValueError("Whole-text extraction belongs to a different manuscript version")
    if Path(source["path"]).suffix.lower() in {".md", ".txt", ".markdown"}:
        if layout and layout.get("sha256") != digest:
            raise ValueError("Original ranges must refer to the authoritative manuscript text")
        return text_of(data)
    if not layout:
        raise ValueError("Register the complete text for the original manuscript before linking passages")
    return text_of(snapshot(layout, root)[0])


def _check_origin(unit, loc, shown, base):
    if "prior_sha256" in loc:
        if loc.get("base_sha256") != hashlib.sha256(base.encode()).hexdigest():
            raise ValueError(f"{unit['id']}: the review no longer refers to the same original passage")
    elif shown != base:
        raise ValueError(f"Original unit no longer matches the approved location for {unit['id']}")


def _separate_locations(root, state, rows):
    """If a review singles out one old paragraph, split its index only, never its TXT."""
    flow = state["revision"]
    layout = flow.get("merge_base", {}).get("unit_spans", {})
    expanded = []
    for unit in flow["units"]:
        spans = unit.get("spans", [])
        loc = unit.get("candidate_location")
        selected = [r for r in rows if len(r["spans"]) == 1 and r["spans"][0] in spans]
        if len(spans) < 2 or not loc or not selected:
            expanded.append(unit)
            continue
        if "part" in loc or unit.get("review_location") or layout.get(unit["id"], spans) != spans:
            raise ValueError(f"{unit['id']}: check the existing section boundaries before splitting")
        before, current, _ = _live_candidate_parts(root, unit)
        _blocks(before, len(spans))
        _blocks(current, len(spans))
        layout.pop(unit["id"], None)
        for n, span in enumerate(spans, 1):
            child = copy.deepcopy(unit)
            row = next((r for r in selected if r["spans"] == [span]), None)
            if row:
                child.update({k: row[k] for k in ("id", "section", "function", "closure")})
            else:
                child["id"] = f"{unit['id']}.{n}"
            child["spans"] = [span]
            child["candidate_location"].update(part=n, total=len(spans))
            layout[child["id"]] = [span]
            expanded.append(child)
    if len(set(u["id"] for u in expanded)) != len(expanded):
        raise ValueError("The selected passage needs a distinct ID")
    flow["units"] = expanded


def _mapped_batch(root, state, record):
    """Place multiple independently selectable passages in one editable delivery."""
    rows = record.get("units")
    if (not isinstance(rows, list) or not rows or "unit" in record or "source_text" in record
            or ("display_text" in record) == ("artifact" in record) or type(record.get("new_batch", False)) is not bool):
        raise ValueError("Use units and one complete batch TXT for a mapped delivery")
    data = (record["display_text"].encode("utf-8") if "display_text" in record
            else snapshot(record["artifact"], root)[0])
    mode = record["mode"]
    parts = _parse_candidate(data, mode)
    anchors = [row.get("anchor") for row in rows]
    if any(a is not None for a in anchors):
        if not all(isinstance(a, str) and a.strip() == a and a and "\n" not in a for a in anchors) or len(set(anchors)) != len(rows):
            raise ValueError("Each named passage needs its own unique heading")
    else:
        anchors = None
    base = _base_text(root, state)
    layout = state["revision"].get("merge_base", {})
    if not all(isinstance(row.get(k), str) and row[k].strip()
               for row in rows for k in ("id", "section", "function", "closure")):
        raise ValueError("Each logical unit needs id, section, function and closure")
    if record["extraction"].get("source_sha256") != state["source_sha256"] or text_of(snapshot(record["extraction"], root)[0]) != base:
        raise ValueError("Use the verified full text for each original position")
    if layout and record["extraction"]["sha256"] != layout["sha256"]:
        raise ValueError("Use the original verified extraction for paragraph coordinates")
    if record.get("new_batch"):
        _separate_locations(root, state, rows)
    planned = [_candidate_unit(root, state, {**record, "unit": row}) for row in rows]
    ids = [p["id"] for p in planned]
    if len(set(ids)) != len(ids):
        raise ValueError("Each passage must have a distinct source unit")
    ranges = sorted((a, b) for u in state["revision"]["units"] if u["id"] in ids or
                    u.get("candidate_location") or u.get("review_location") for a, b in u["spans"])
    if any(b > c for (_, b), (c, _) in zip(ranges, ranges[1:])):
        raise ValueError("The registered batches overlap in the source")
    fresh = record.get("new_batch", False)
    supplied = record.get("batch_path") or record.get("artifact", {}).get("path")
    requested = _batch_path(root, supplied) if supplied else None
    def editing_key(unit):
        review = unit.get("review_location")
        if requested and review and _batch_path(root, review["path"]) == requested:
            return "review_location"
        return "candidate_location"

    existing = [u[editing_key(u)] for u in planned if u.get(editing_key(u))]
    prior = None if fresh or not existing else existing[0]
    if prior:
        path = _batch_path(root, prior["path"])
        if supplied is not None and path != _batch_path(root, supplied):
            raise ValueError("Edit this batch in its registered TXT")
    else:
        path = _batch_path(root, supplied) if supplied else _next_path(root, state, record, rows[0]["section"])
        for other in state["revision"]["units"]:
            if any(_batch_path(root, other[k]["path"]) == path for k in ("candidate_location", "review_location") if k in other):
                raise ValueError("Use a separate file for the explicitly requested review batch")
    protected = [state["authoritative_manuscript"], record["extraction"]["path"], layout.get("path")]
    protected.extend(s.get("path") for s in state["sources"])
    if any(p and resolve(p, root) == path for p in protected):
        raise ValueError("An editable candidate cannot replace a source or its extraction")
    _register_number(root, state, path)
    location = {"path": path.relative_to(root).as_posix(), "heading": LABELS[mode][1]}
    if prior:
        if prior["heading"] != location["heading"] or any(loc["path"] != prior["path"] for loc in existing):
            raise ValueError("The named passages must belong to one existing TXT")
        anchors = prior.get("anchors")
        registered = {loc.get("part", 1) for loc in existing}
        total = prior.get("total", 1)
        current = _parse_candidate(path.read_bytes(), mode)
        if current[0] != parts[0]:
            raise ValueError("Keep the original sections unchanged when updating a batch")
        old_blocks = _blocks(current[1], total, anchors)
        changed_blocks = _blocks(parts[1], total, anchors)
        if any(old_blocks[i] != changed_blocks[i] for i in range(total) if i + 1 not in registered):
            raise ValueError("An unselected or superseded section in the existing batch was changed")
    if anchors:
        location["anchors"] = anchors
    cache = {}
    for index, unit in enumerate(planned, 1):
        uid = unit["id"]
        old = unit.get(editing_key(unit))
        if prior and (not old or (rows[index-1].get("anchor") and
                (not anchors or anchors[old["part"] - 1] != rows[index-1]["anchor"]))):
            raise ValueError(f"{uid}: keep the registered section in its existing batch")
        loc = old if prior else dict(location, part=index, total=len(rows))
        shown, _, _ = _located_parts(parts, loc)
        if unit.get("approval_binding"):
            raise ValueError(f"{uid}: resolve the previous version-bound approval first")
        origin = passage_at_spans(base, unit["spans"])
        if layout and layout["unit_spans"].setdefault(uid, unit["spans"]) != unit["spans"]:
            raise ValueError(f"{uid}: inconsistent source coordinates")
        if fresh and old:
            if unit.get("review_location"):
                raise ValueError(f"{uid}: resolve the open review first")
            before, current, _ = _live_candidate_parts(root, unit, cache=cache)
            _check_origin(unit, old, before, origin)
            expected = origin if unit["status"] == "RETAINED" else current
            if shown != expected:
                raise ValueError(f"{uid}: start this review with the latest selected passage")
            loc.update(prior_sha256=hashlib.sha256(shown.encode()).hexdigest(),
                       base_sha256=hashlib.sha256(origin.encode()).hexdigest())
            unit["review_location"] = loc
        elif prior:
            _check_origin(unit, old, shown, origin)
        else:
            _check_origin(unit, loc, shown, origin)
            unit["candidate_location"] = loc
    errors = validate_revision_locations(state, root)
    if errors:
        raise ValueError("; ".join(errors))
    issues = {item for u in planned + rows for item in u.get("evidence_issues", [])}
    checked = _check_delivery(record, parts, {"evidence_issues": sorted(issues), "candidate_location": location}, root)
    return path, data, parts, ids, location, prior, checked


def save_candidate(root, record):
    """Deliver one verified editable TXT. Register its location only in an existing project."""
    root = Path(root).resolve()
    if "units" in record or "new_batch" in record:
        with _review_state_write(root) as commit:
            state = _candidate_project(root)
            path, data, parts, ids, location, prior, checked = _mapped_batch(root, state, record)
            _write_candidate(path, data, record, prior)
            commit(state)
            return _saved_candidate(path, data, ids, location, record, root, parts[0], checked)
    record, data, parts = _candidate_input(root, record)
    if not _has_project(root):
        checked = _check_delivery(record, parts, None, root)
        with _review_lock(root / ".pp-candidate.lock"):
            if _has_project(root):
                raise ValueError("Project initialized during delivery; retry against its current state")
            path, previous = _standalone_path(root, record)
            _write_candidate(path, data, record, previous, standalone_original=parts[0])
            location = {"path": path.name, "heading": LABELS[record["mode"]][1]}
            unit_id = path.stem if "source_text" in record else record["unit"]["id"]
            return _saved_candidate(path, data, unit_id, location, record, root, parts[0], checked)
    with _review_state_write(root) as commit:
        state = _candidate_project(root)
        unit = _candidate_unit(root, state, record)
        checked = _check_delivery(record, parts, unit, root)
        previous = unit.get("candidate_location")
        supplied = record.get("batch_path")
        artifact = record.get("artifact", {}).get("path")
        if supplied is None and artifact is not None:
            supplied = artifact
        if previous:
            path = _batch_path(root, previous["path"])
            if supplied is not None and _batch_path(root, supplied) != path:
                raise ValueError("Edit this batch in its registered TXT")
        else:
            if supplied is None:
                supplied = _next_path(root, state, record, unit["section"]).as_posix()
            path = _batch_path(root, supplied)
            if record.get("candidate_id") and path.is_file() and not artifact:
                # Reuse the original bytes (including Windows line endings) for an exact text match.
                actual = path.read_bytes()
                if text_of(actual) == text_of(data):
                    data = actual
        location = {"path": path.relative_to(root).as_posix(), "heading": LABELS[record["mode"]][1]}
        if previous and previous != location:
            raise ValueError("The registered batch file or revised-text heading changed")
        protected = [record["extraction"]["path"], state["authoritative_manuscript"]]
        layout = state["revision"].get("merge_base")
        if layout:
            protected.append(layout["path"])
            if record["extraction"]["sha256"] != layout["sha256"] or layout["unit_spans"].setdefault(unit["id"], unit["spans"]) != unit["spans"]:
                raise ValueError("Use the original verified extraction and source coordinates")
        protected.extend(s["path"] for s in state.get("sources", []) if s.get("path"))
        if any(resolve(p, root) == path for p in protected):
            raise ValueError("An editable candidate cannot replace a project source or its extraction")
        _register_number(root, state, path)
        for other in state["revision"]["units"]:
            if other.get("review_location") and _batch_path(root, other["review_location"]["path"]) == path:
                raise ValueError("The candidate file belongs to an existing review")
            located = other.get("candidate_location")
            if not located or other is unit:
                continue
            other_path = _batch_path(root, located["path"])
            if other_path == path:
                raise ValueError("The candidate file or number belongs to a different batch")
            if any(a < d and c < b for a, b in unit["spans"] for c, d in other["spans"]):
                raise ValueError("The registered batches overlap in the source")
        _write_candidate(path, data, record, previous)
        if not previous:
            unit["candidate_location"] = location
            commit(state)
        return _saved_candidate(path, data, unit["id"], location, record, root, parts[0], checked)


def _active_text(root, state, unit, base):
    spans = state["revision"].get("merge_base", {}).get("unit_spans", {}).get(unit["id"], unit["spans"])
    original = passage_at_spans(base, spans)
    if unit["status"] == "RETAINED":
        return original
    before, current, _ = _live_candidate_parts(root, unit)
    _check_origin(unit, unit["candidate_location"], before, original)
    return current


def _save_live_decision(root, record, intent, response):
    """A decision follows an existing passage, without freezing or copying its text."""
    root = Path(root).resolve()
    if not isinstance(response, str) or not response.strip():
        raise ValueError("The author's actual response is required")
    choices = record.get("decisions") if intent == "BATCH" else [{"intent": intent, "record": record}]
    if not isinstance(choices, list) or not choices:
        raise ValueError("A decision needs a selection")
    with _review_state_write(root) as commit:
        state = _candidate_project(root)
        base = _base_text(root, state)
        plan = state["revision"]["units"]
        changed = {}
        for choice in choices:
            item, action = choice["record"], choice["intent"]
            uid = item["unit"]
            if isinstance(uid, dict):
                uid = _candidate_unit(root, state, item)["id"]
            found = [u for u in plan if u["id"] == uid]
            if len(found) != 1 or uid in changed:
                raise ValueError("Each choice must name one distinct registered passage")
            unit = found[0]
            path = _batch_path(root, item["artifact"]["path"])
            data, _ = snapshot(item["artifact"], root)
            keys = [k for k in ("candidate_location", "review_location")
                    if k in unit and _batch_path(root, unit[k]["path"]) == path]
            if len(keys) != 1:
                raise ValueError(f"{uid}: select the exact registered batch TXT")
            key = keys[0]
            loc = unit[key]
            mode, parts = _candidate_sections(data)
            if LABELS[mode][1] != loc["heading"]:
                raise ValueError(f"{uid}: the revision heading changed")
            before, _, _ = _located_parts(parts, loc)
            spans = state["revision"].get("merge_base", {}).get("unit_spans", {}).get(uid, unit["spans"])
            _check_origin(unit, loc, before, passage_at_spans(base, spans))
            if action in {"APPROVE_CURRENT", "RETAIN_CURRENT"}:
                if key == "review_location":
                    if _active_text(root, state, unit, base) != before:
                        raise ValueError(f"{uid}: the author's previous TXT changed since this review")
                    if action == "APPROVE_CURRENT":
                        unit["candidate_location"] = loc
                    elif unit["status"] != "RETAINED":
                        # Keeping a review's starting text means keeping the previous live pointer.
                        action = "APPROVE_CURRENT"
                for old in state.get("approved_decisions") or []:
                    if (isinstance(old, dict) and old.get("unit_id") == uid
                            and old.get("status") in ACCEPTED and old.get("path")):
                        old["status"] = "SUPERSEDED"
                unit.pop("review_location", None)
                unit.pop("last_review", None)
                unit.update(status="APPROVED" if action == "APPROVE_CURRENT" else "RETAINED",
                            source_sha256=state["source_sha256"], author_response=response, live_choice=True)
            elif action in {"REJECT", "DEFER", "PARTIAL"}:
                if key == "review_location":
                    if action == "REJECT":
                        unit.pop("review_location")
                    unit["review_response"] = {"intent": action, "author_response": response}
                else:
                    unit.pop("live_choice", None)
                    unit.update(status="PENDING", last_review={"intent": action, "author_response": response})
            else:
                raise ValueError("Use an explicit decision for the indicated passage")
            changed[uid] = choice["intent"]
        state["revision"].pop("merge_approval", None)
        errors = validate_revision_locations(state, root)
        if errors:
            raise ValueError("; ".join(errors))
        commit(state)
        if load_project(root)["revision"] != state["revision"]:
            raise ValueError("The updated manuscript locations could not be read back")
        return {"status": "CHOICE_RECORDED", "choices": changed, "errors": [],
                "offer_polish_for": [uid for uid, action in changed.items() if action == "APPROVE_CURRENT"]}


def read_adopted(root, unit_id):
    """Read the committed selection and recover its text from the verified review artifact."""
    root = Path(root).resolve()
    state = load_project(root)
    flow = state["revision"]
    matches = [unit for unit in flow["units"] if unit["id"] == unit_id]
    if len(matches) == 1 and matches[0].get("candidate_location"):
        unit = matches[0]
        errors = validate_revision_locations(state, root)
        if errors or not unit.get("live_choice"):
            raise ValueError("; ".join(errors) or "This editable batch has no recorded choice")
        return {"status": unit["status"], "unit": unit_id, "location": unit["candidate_location"],
                "text": _active_text(root, state, unit, _base_text(root, state)),
                "author_response": unit["author_response"], "errors": []}
    if len(matches) != 1 or matches[0].get("status") not in ACCEPTED:
        raise ValueError("This unit has no saved adoption")
    unit = matches[0]
    binding = unit.get("approval_binding")
    if not binding or not str(unit.get("author_response") or "").strip():
        raise ValueError("The unit has no version-bound author response")
    if (binding["unit"]["id"] != unit_id or unit.get("source_sha256") != binding["source"]["sha256"]
            or unit.get("approved_artifact_sha256") != binding["artifact"]["sha256"]):
        raise ValueError("The saved adoption does not match its source, unit or artifact")
    record = _approval_reference(binding)
    versions = [v for v, r in flow.get("candidate_versions", {}).items() if r == record]
    version = unit.get("approved_candidate_version")
    if version not in versions:
        version = versions[0] if len(versions) == 1 else None
    if len(versions) > 1 and version is None:
        raise ValueError("The saved adoption identifies multiple candidate versions")
    original, revised, _ = candidate_parts(binding, root)
    selected = revised if unit["status"] == "APPROVED" else original
    if hashlib.sha256(selected.encode("utf-8")).hexdigest() != binding["text_sha256"]:
        raise ValueError("The saved adoption and selected text differ")
    return {"status": unit["status"], "unit": unit_id, "version": version,
            "artifact_sha256": binding["artifact"]["sha256"], "source_sha256": binding["source"]["sha256"],
            "text": selected, "author_response": unit["author_response"], "errors": []}


def _word_text_offsets(xml, text_tag):
    """Locate original UTF-8 text contents without reserializing Word namespaces or markup."""
    parser = expat.ParserCreate(namespace_separator="}")
    offsets = []
    tag = text_tag[1:]  # Expat omits ElementTree's opening namespace brace.
    opening_tag = re.compile(rb"""<(?:[^>'"]|"[^"]*"|'[^']*')*>""")

    def start(name, attrs):
        if name == tag:
            at = parser.CurrentByteIndex
            opening = opening_tag.match(xml, at)
            if not opening:
                raise ValueError("Word text locations require UTF-8 document XML")
            offsets.append([at, opening.end(), None])

    def end(name):
        if name == tag:
            offsets[-1][2] = parser.CurrentByteIndex

    def check_encoding(version, encoding, standalone):
        if encoding and encoding.lower().replace("-", "") != "utf8":
            raise ValueError("Word export requires UTF-8 document XML")

    def reject_doctype(*args):
        raise ValueError("A Word document part cannot contain a DTD")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.XmlDeclHandler = check_encoding
    parser.StartDoctypeDeclHandler = reject_doctype
    parser.Parse(xml, True)
    return offsets


def _word_paragraphs(body, w, base):
    """Map the verified extraction to visible body and table paragraphs, in document order."""
    paragraphs = []
    cursor = 0
    field_depth = 0
    skip = {w + k for k in ("del", "moveFrom", "drawing", "pict", "object", "txbxContent")}
    skip.add("{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent")

    def paragraph(p, editable):
        nonlocal cursor, field_depth
        runs, barriers = [], set()
        length = 0

        def visit(node, writable, style=None):
            nonlocal length, field_depth
            tag = node.tag
            if tag in (w + "rPr", w + "pPr"):
                return
            if tag in skip:
                barriers.add(length)
                return
            if tag == w + "fldChar":
                barriers.add(length)
                kind = node.get(w + "fldCharType")
                field_depth += (kind == "begin") - (kind == "end")
                if field_depth < 0:
                    raise ValueError("Unbalanced Word field")
                return
            if tag in (w + "t", w + "tab", w + "br", w + "cr"):
                value = (node.text or "") if tag == w + "t" else ("\t" if tag == w + "tab" else "\n")
                if value:
                    allowed = writable and field_depth == 0 and tag == w + "t" and len(node) == 0
                    runs.append((length, length + len(value), node, value, allowed, style))
                    length += len(value)
                return
            if tag == w + "r":
                properties = node.find(w + "rPr")
                style = ET.tostring(properties) if properties is not None else b""
            elif tag != w + "p":
                # An inline object, bookmark, hyperlink, revision or field is an edit boundary.
                barriers.add(length)
                writable = False
            for child in node:
                visit(child, writable, style)

        visit(p, editable)
        text = "".join(entry[3] for entry in runs)
        if not text.strip():
            return
        start = base.find(text, cursor)
        if start == -1 or base[cursor:start].strip():
            raise ValueError("The complete extraction does not match the visible Word paragraphs in order")
        paragraphs.append((start, start + len(text), text, runs, barriers))
        cursor = start + len(text)

    def walk(block):
        for node in block:
            if node.tag == w + "p":
                paragraph(node, block is body)
            elif node.tag not in skip:
                walk(node)

    walk(body)
    if field_depth or base[cursor:].strip():
        raise ValueError("Incomplete Word paragraph or field mapping")
    return paragraphs


def _word_edits(xml, base, edits):
    root = ET.fromstring(xml)
    w = root.tag.rpartition("}")[0] + "}"
    if root.tag not in ("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
                        "{http://purl.oclc.org/ooxml/wordprocessingml/main}document"):
        raise ValueError("Missing Word main document")
    body = root.find(w + "body")
    if body is None:
        raise ValueError("Missing Word document body")
    locations = dict(zip(root.iter(w + "t"), _word_text_offsets(xml, w + "t"), strict=True))
    paragraphs = _word_paragraphs(body, w, base)
    changes = defaultdict(list)
    for start, end, replacement in edits:
        parts = [p for p in paragraphs if start < p[1] and end > p[0]]
        if not parts or start < parts[0][0] or end > parts[-1][1]:
            raise ValueError("An approved edit has no matching Word paragraph range")
        # A logical unit may span paragraphs. Preserve their boundaries and any intervening objects.
        new_parts = [replacement]
        if len(parts) > 1:
            pieces = re.split(r"(\n+)", replacement)
            separators = [base[p[1]:q[0]] for p, q in zip(parts, parts[1:])]
            if pieces[1::2] != separators:
                raise ValueError("The edit changes Word paragraph boundaries; review their placement")
            new_parts = pieces[::2]
        for (p_start, p_end, original, runs, barriers), new in zip(parts, new_parts):
            left, right = max(start, p_start) - p_start, min(end, p_end) - p_start
            old = original[left:right]
            if old == new:
                continue
            matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
            for op, a, b, c, d in matcher.get_opcodes():
                if op == "equal":
                    continue
                a, b = left + a, left + b
                insert = new[c:d]
                if any(ch in insert for ch in "\r\n\t"):
                    raise ValueError("This edit requires new Word break or tab markup")
                touched = [run for run in runs if a < run[1] and b > run[0]]
                if a == b:
                    adjacent = [run for run in runs if run[0] <= a <= run[1] and run[4]]
                    if len({run[5] for run in adjacent}) > 1:
                        raise ValueError("The insertion is between different Word run styles")
                    touched = adjacent[:1]
                if (not touched or any(not run[4] for run in touched) or
                        any(a < mark < b or a == b == mark for mark in barriers)):
                    raise ValueError("An approved edit intersects protected Word content or an ambiguous anchor")
                if insert and len({run[5] for run in touched}) > 1:
                    raise ValueError("An edit spans different Word run styles; confirm a narrower range")
                for lo, hi, node, _, _, _ in touched:
                    changes[node].append((max(a, lo) - lo, min(b, hi) - lo, insert))
                    insert = ""

    patches = []
    space = "{http://www.w3.org/XML/1998/namespace}space"
    for node, replacements in changes.items():
        value = node.text
        for a, b, insert in sorted(replacements, reverse=True):
            value = value[:a] + insert + value[b:]
        at, content, end = locations[node]
        patches.append((content, end, escape(value).encode("utf-8")))
        if value != value.strip(" ") and node.get(space) != "preserve":
            if space in node.attrib:
                raise ValueError("An edit requires changing explicit Word whitespace handling")
            patches.append((content - 1, content - 1, b' xml:space="preserve"'))
    chunks = []
    cursor = 0
    for a, b, insert in sorted(patches):
        chunks.extend((xml[cursor:a], insert))
        cursor = b
    chunks.append(xml[cursor:])
    xml = b"".join(chunks)
    ET.fromstring(xml)  # Refuse characters unrepresentable in XML before publishing the copy.
    return xml


def write_merged_docx(stream, source_bytes, base_text, edits):
    """Fill authorized content into a copy, retaining every other package part and relationship."""
    try:
        with zipfile.ZipFile(io.BytesIO(source_bytes)) as source:
            members = source.namelist()
            main = "word/document.xml"
            if not {main, "_rels/.rels", "[Content_Types].xml"}.issubset(members) or len(set(members)) != len(members):
                raise ValueError("Invalid or ambiguous Word package")
            rel_tag = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
            types = {"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                     "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument"}
            links = [r for r in ET.fromstring(source.read("_rels/.rels")).findall(rel_tag)
                     if r.get("Type") in types]
            if (len(links) != 1 or links[0].get("TargetMode", "Internal") != "Internal" or
                    links[0].get("Target") not in (main, "/" + main)):
                raise ValueError("The registered Word main part does not resolve to word/document.xml")
            override_tag = "{http://schemas.openxmlformats.org/package/2006/content-types}Override"
            mime = [o.get("ContentType") for o in ET.fromstring(source.read("[Content_Types].xml")).findall(override_tag)
                    if o.get("PartName") == "/" + main]
            if mime != ["application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"]:
                raise ValueError("The main part must be an ordinary DOCX document")
            if edits and any(name.lower().startswith("_xmlsignatures/") for name in members):
                raise ValueError("Editing a digitally signed Word document would invalidate its signature")
            updated = _word_edits(source.read(main), base_text, edits)
            with zipfile.ZipFile(stream, "w") as target:
                target.comment = source.comment
                for item in source.infolist():
                    data = updated if item.filename == main else source.read(item)
                    target.writestr(copy.copy(item), data)
    except (zipfile.BadZipFile, expat.ExpatError, ET.ParseError, RuntimeError) as exc:
        raise ValueError(f"Cannot export the original Word package: {exc}") from exc


def _replacement_edits(text, spans, picked, uid, *, live_word=False):
    """A non-contiguous batch cannot delete the text between its ranges."""
    separated = any(text[s[1]:t[0]].strip() for s, t in zip(spans, spans[1:]))
    try:
        replacements = _blocks(picked, len(spans)) if separated else [picked]
    except ValueError as exc:
        raise ValueError(f"{uid}: {exc}") from exc
    ranges = spans if separated else [(spans[0][0], spans[-1][1])]
    for (start, end), new in zip(ranges, replacements, strict=True):
        segment = text[start:end]
        if not segment.strip():
            raise ValueError(f"Cannot place a revision into a blank unit: {uid}")
        if live_word:
            separators = re.findall(r"\n+", segment.strip())
            paragraphs = re.split(r"\n+", new)
            if len(separators) == len(paragraphs) - 1:
                new = paragraphs[0] + "".join(sep + p for sep, p in zip(separators, paragraphs[1:]))
        start += len(segment) - len(segment.lstrip())
        end -= len(segment) - len(segment.rstrip())
        yield start, end, new


def _final_body_budget(root, state, base, base_hash, parts, choices):
    """Count the assembled passages in the author's actual journal counting file."""
    budget = state["body_budget"]
    baseline = budget["baseline"]
    data, digest = snapshot(baseline, root)
    counted = text_of(data)
    if (baseline.get("adoption_status") != "USER_ADOPTED" or
            baseline.get("source_sha256") != state["source_sha256"] or
            budget.get("baseline_status") != "CURRENT" or
            count_text(counted, budget["unit"]) != budget.get("current")):
        raise ValueError("Refresh the adopted journal counting file before checking the final length")
    patches = []
    for unit, part, selected in zip(state["revision"]["units"], parts, choices, strict=True):
        if not unit.get("counted_in_budget", unit["section"] not in LATE):
            continue
        spans = part["spans"] if digest == base_hash else unit.get("spans")
        current = passage_at_spans(counted, spans)
        original = passage_at_spans(base, part["spans"])
        binding = unit.get("approval_binding") or {}
        if (current not in (original, selected) and
                (binding.get("source", {}).get("sha256") != state["source_sha256"]
                 or binding.get("unit", {}).get("id") != unit["id"]
                 or binding.get("text_sha256") != hashlib.sha256(current.encode("utf-8")).hexdigest())):
            raise ValueError(f"Verify the original or previously adopted passage in the counting file for {unit['id']}")
        if current == selected:
            patches.extend((a, b, counted[a:b]) for a, b in spans)
            continue
        patches.extend(_replacement_edits(counted, spans, selected, unit["id"]))
    patches.sort()
    if any(left[1] > right[0] for left, right in zip(patches, patches[1:])):
        raise ValueError("The registered passages overlap in the journal counting file")
    for start, end, replacement in reversed(patches):
        counted = counted[:start] + replacement + counted[end:]
    current = budget["current"]
    decision = calculate_body_budget(limit=budget["limit"], current=current, replaced=current,
                                     candidate=count_text(counted, budget["unit"]), unit=budget["unit"])
    if not decision.candidate_allowed:
        raise ValueError(f"The current batch texts yield {decision.projected} {budget['unit']} against the journal limit of {budget['limit']}")
    return {"projected": decision.projected, "unit": budget["unit"], "limit": budget["limit"]}


def _merge_view(root, state, request):
    """Bind units in plan order and assemble only the text covered by the request."""
    errors = validate_revision_locations(state, Path(root).resolve())
    if errors:
        raise ValueError("; ".join(errors))
    if resolve(state["project_root"], root) != Path(root).resolve():
        raise ValueError("Merge authorization belongs to a different project")
    if not isinstance(request, dict) or set(request) - {"scope", "units", "original_units", "keep_unmapped_original", "output"}:
        raise ValueError("Specify merge scope and units, without supplying replacement text")
    scope = request.get("scope")
    ids = request.get("units")
    originals = request.get("original_units", [])
    if scope not in ("selected", "whole") or not isinstance(ids, list) or not ids:
        raise ValueError("A whole or selected merge needs an explicit nonempty unit list")
    keep_unmapped = request.get("keep_unmapped_original", False)
    if type(keep_unmapped) is not bool or (keep_unmapped and scope != "whole"):
        raise ValueError("Keeping original text outside planned ranges requires a whole-manuscript request")
    if not isinstance(originals, list) or any(not isinstance(i, str) or not i for i in ids + originals):
        raise ValueError("Invalid unit ID in merge scope")
    selected, keep = set(ids), set(originals)
    if len(selected) != len(ids) or len(keep) != len(originals) or (scope == "selected" and not keep <= selected):
        raise ValueError("Duplicate or out-of-scope merge unit")
    if scope == "whole":
        selected.update(keep)
    plan = state["revision"]["units"]
    known = {u["id"] for u in plan}
    if len(known) != len(plan) or not selected <= known or (scope == "whole" and selected != known):
        raise ValueError("Merge scope does not match the project unit plan")

    authority = resolve(state["authoritative_manuscript"], root)
    output = resolve(request["output"], root) if "output" in request else None
    is_word = output is not None and output.suffix.lower() == ".docx"
    if output is not None:
        if output == authority:
            raise ValueError("Choose a new output file, separate from the source manuscript")
        if is_word and (scope != "whole" or authority.suffix.lower() != ".docx"):
            raise ValueError("A Word copy requires whole-manuscript authorization and a DOCX source")
        if not is_word and output.suffix.lower() != ".txt":
            raise ValueError("Choose a new TXT or DOCX output file")
    source_data, source_hash = snapshot({"path": str(authority), "sha256": state["source_sha256"]}, root)
    view = {"source": str(authority), "source_sha256": source_hash, "scope": scope, "units": [],
            "keep_unmapped_original": keep_unmapped}
    base_text = ""
    layout = state["revision"].get("merge_base", {})
    live_ids = {u["id"] for u in plan if u.get("candidate_location")}
    if scope == "whole" or keep or selected & live_ids:
        if layout:
            if layout.get("scope") != "whole" or layout.get("source_sha256") != source_hash:
                raise ValueError("Whole-text extraction belongs to a different manuscript version")
            if authority.suffix.lower() in {".md", ".txt", ".markdown"}:
                if layout.get("sha256") != source_hash:
                    raise ValueError("Original ranges must refer to the authoritative manuscript text")
                base_data, base_hash = source_data, source_hash
            else:
                base_data, base_hash = snapshot(layout, root)
        elif authority.suffix.lower() in {".md", ".txt", ".markdown"}:
            base_data, base_hash = source_data, source_hash
        else:
            raise ValueError("Register the verified complete UTF-8 extraction and its original unit ranges in revision.merge_base")
        base_text = text_of(base_data)
        view["base_sha256"] = base_hash

    whole_text = base_text
    chunks = []
    edits = []
    occupied, cache = [], {}
    for unit in plan:
        uid = unit["id"]
        if uid not in selected:
            continue
        binding = unit.get("approval_binding") or {}
        choice = "ORIGINAL" if uid in keep else unit.get("status")
        if uid in live_ids and uid not in keep:
            if (unit.get("last_review") or {}).get("intent") in {"REJECT", "PARTIAL", "DEFER"}:
                raise ValueError(f"Resolve the author's pending decision on {uid} before including its revision")
            choice = "ORIGINAL" if choice == "RETAINED" else "LIVE"
            binding = {}
        part = {"id": uid, "choice": choice}
        if choice == "ORIGINAL":
            part["decision_at_merge"] = [unit.get("status"), unit.get("approved_artifact_sha256")]
            picked = None
        elif choice == "LIVE":
            before, picked, _ = _live_candidate_parts(root, unit, cache=cache)
            part["candidate_location"] = unit["candidate_location"]
        else:
            if (choice not in ACCEPTED or not isinstance(unit.get("author_response"), str) or not unit["author_response"].strip() or
                    unit.get("source_sha256") != source_hash or binding.get("unit", {}).get("id") != uid):
                raise ValueError(f"Missing a current, version-bound author decision for {uid}")
            if (resolve(binding["source"]["path"], root) != authority or binding["source"]["sha256"] != source_hash or
                    binding["artifact"]["sha256"] != unit.get("approved_artifact_sha256")):
                raise ValueError(f"Approval refers to another source or candidate for {uid}")
            before, revised, _ = candidate_parts(binding, root)
            picked = revised if choice == "APPROVED" else before
            if hashlib.sha256(picked.encode("utf-8")).hexdigest() != binding["text_sha256"]:
                raise ValueError(f"Selected text differs from the approved version for {uid}")
            part["artifact_sha256"] = binding["artifact"]["sha256"]
            part["accepted_extraction_sha256"] = binding["extraction"]["sha256"]
            part["accepted_unit"] = binding["unit"]

        if scope == "whole" or choice in {"LIVE", "ORIGINAL"}:
            spans = layout.get("unit_spans", {}).get(uid)
            on_base = binding.get("extraction", {}).get("sha256") == base_hash
            if spans is None and on_base:
                spans = binding["unit"]["spans"]
            if spans is None and choice == "LIVE":
                spans = unit.get("spans")
            if (spans is None and not binding and unit.get("counted_in_budget", unit["section"] not in LATE)
                    and state["body_budget"]["baseline"].get("sha256") == base_hash):
                spans = unit.get("spans")
            original = passage_at_spans(whole_text, spans)
            if on_base and spans != binding["unit"]["spans"]:
                raise ValueError(f"Original unit no longer matches the approved location for {uid}")
            if choice == "LIVE":
                _check_origin(unit, unit["candidate_location"], before, original)
            elif (on_base or is_word) and choice != "ORIGINAL" and before != original:
                raise ValueError(f"Original unit no longer matches the approved location for {uid}")
            part["spans"] = spans
            if choice == "ORIGINAL":
                picked = original
            if scope == "whole" and picked != original:
                for start, end, text in _replacement_edits(whole_text, spans, picked, uid,
                                                          live_word=is_word and choice == "LIVE"):
                    occupied.append((start, end))
                    edits.append((start, end, text))
            else:
                occupied.extend((a, b) for a, b in spans)
        part["text_sha256"] = hashlib.sha256(picked.encode("utf-8")).hexdigest()
        view["units"].append(part)
        chunks.append(picked)

    occupied.sort()
    if any(left[1] > right[0] for left, right in zip(occupied, occupied[1:])):
        raise ValueError("Original ranges overlap across merge units")
    if scope == "whole":
        if any(part["choice"] == "LIVE" for part in view["units"]) and not _local_without_budget(state):
            view["body_budget"] = _final_body_budget(root, state, base_text, base_hash, view["units"], chunks)
        if not keep_unmapped:
            end_of_last = 0
            for start, end in occupied:
                if whole_text[end_of_last:start].strip():
                    raise ValueError("Original text outside the unit plan needs an explicit decision to retain it")
                end_of_last = end
            if whole_text[end_of_last:].strip():
                raise ValueError("Original text outside the unit plan needs an explicit decision to retain it")
        for start, end, replacement in sorted(edits, reverse=True):
            whole_text = whole_text[:start] + replacement + whole_text[end:]
        text = whole_text
    else:
        text = "\n\n".join(chunks)
    view["text_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    word_inputs = (source_data, base_text, edits) if is_word else None
    if output is not None:
        view["output"] = str(output)
    return view, text, word_inputs


def _require_word_request(record, reply, prompt=None):
    if not isinstance(record, dict) or Path(str(record.get("output", ""))).suffix.lower() != ".docx":
        return
    # Ambiguous requests can be resolved by a scoped offer followed by an affirmative reply.
    answer = reply.strip().strip("。.!！").lower()
    assent = re.fullmatch(r"(?:好[的啊呀]?|可以|确认|同意|对|是的?|行|没问题|ok(?:ay)?|yes|sure|go ahead|please do)", answer)
    replying_to_offer = bool(prompt and assent)
    statement = prompt.strip().lower() if replying_to_offer else reply.strip().lower()
    chinese = (r"(?:你希望|要我|麻烦|请|现在|就|可以|帮我|给我|要)*(?:(?:把|将|按)[^，。！？]*)?"
               r"(?:合稿(?:吧|了|吗)?$|(?:合成|合并|并成|另存|生成|导出|整理成).*"
               r"(?:终稿|定稿|完整稿|全文|word|\.docx))")
    english = (r"(?:(?:shall i|would you like me to|please|now)\s+)*(?:merge|assemble|export|save|create|produce)\b.*"
               r"\b(?:manuscript|draft|document|word|docx|copy)\b")
    doubtful = r"[不没别]|等我|再说|再合稿|还是|或者|\b(?:not|never|later|if|or|whether|how|without)\b|n['’]t\b"
    clauses = [c.strip() for c in re.split(r"[，,；;。！？!?]", statement)]
    direct = any(re.match(chinese + "|" + english, clause) for clause in clauses)
    for clause in clauses:
        if re.search(r"合稿|合成|合并|导出|生成|word|docx|merge|export", clause) and re.search(doubtful, clause):
            direct = False
    if re.search(r"如果|等我|或者|还是|\b(?:if|when|or)\b", statement):
        direct = False
    if not replying_to_offer and re.search(r"[？?]|吗|么", statement):
        direct = False
    if not direct:
        raise ValueError("Word delivery needs the author's explicit merge request or agreement to a clear merge offer")


def _authorized_scope(view):
    # The scope fixes each live TXT and its section. The editor may update the prose before delivery.
    if not any(part["choice"] == "LIVE" for part in view["units"]):
        return view
    saved = copy.deepcopy(view)
    del saved["text_sha256"]
    saved.pop("body_budget", None)  # Recount the mutable TXT files when delivering the final copy.
    for part in saved["units"]:
        if part["choice"] == "LIVE":
            del part["text_sha256"]
    return saved


def authorize_merge(root, record, utterance, author_prompt=None):
    """Propose a separate, versioned merge scope using the author's actual reply."""
    try:
        if not isinstance(utterance, str) or not utterance.strip():
            raise ValueError("The author's merge request is required")
        if author_prompt is not None and (not isinstance(author_prompt, str) or not author_prompt.strip()):
            raise ValueError("Record the actual merge question when authorization is a reply")
        _require_word_request(record, utterance, author_prompt)
        state = load_project(root)
        view, _, _ = _merge_view(root, state, record)
        approval = {
            "request": copy.deepcopy(record), "author_response": utterance, "versions": _authorized_scope(view),
        }
        if author_prompt is not None:
            approval["author_prompt"] = author_prompt
        state["revision"]["merge_approval"] = approval
        return {"status": "PROPOSED", "errors": [], "proposed_state": state, "write_allowed": False}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {"status": "MERGE_BLOCKED", "errors": [str(exc)]}


def merge_confirmed(root):
    """Use only the saved scope. An authorized file export is published without replacement."""
    try:
        state = load_project(root)
        approval = state["revision"].get("merge_approval")
        if not isinstance(approval, dict) or not isinstance(approval.get("author_response"), str) or not approval["author_response"].strip():
            raise ValueError("No saved author authorization to merge this scope")
        _require_word_request(approval["request"], approval["author_response"], approval.get("author_prompt"))
        view, text, word_inputs = _merge_view(root, state, approval["request"])
        if _authorized_scope(view) != approval["versions"]:
            raise ValueError("Merge scope, source or selected version has changed since authorization")
        if load_project(root) != state:
            raise ValueError("The project changed during assembly; read the current decisions before exporting")
        result = {"status": "MERGED", "errors": [], "text_sha256": view["text_sha256"],
                  "unit_ids": [u["id"] for u in view["units"]], "scope": view["scope"]}
        if "body_budget" in view:
            result["body_budget"] = view["body_budget"]
        if "output" not in view:
            return {**result, "text": text}
        output = Path(view["output"])
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
                temporary = Path(temp.name)
                if word_inputs is None:
                    temp.write(text.encode("utf-8"))
                else:
                    write_merged_docx(temp, *word_inputs)
            if word_inputs is not None:
                latest = load_project(root)
                if latest != state or _merge_view(root, latest, approval["request"])[0] != view:
                    raise ValueError("The manuscript, candidate or approval changed while preparing the Word copy")
            if os.name == "nt":
                temporary.rename(output)  # Windows rename refuses an existing target.
            else:
                os.link(temporary, output)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return {**result, "output": str(output)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {"status": "MERGE_BLOCKED", "errors": [str(exc)]}


def sync_status(record, root):
    result = {"write_allowed": False, "translation_verified": False}
    if record.get("authorized") is not True:
        return {**result, "status": "AUTHORIZATION_REQUIRED"}
    try:
        _, digest = snapshot(record["chinese"], root)
        if not record.get("unit_id") or record.get("chinese_status") not in {"CANDIDATE", "APPROVED"}:
            raise ValueError("Corresponding logical unit and Chinese adoption state are required")
        english = record.get("english")
        if english is not None:
            snapshot(english, root)
        return {**result, "status": "CURRENT" if english is not None and digest == record.get("english_based_on_sha256") else "UPDATE_CANDIDATE",
                "chinese_sha256": digest, "candidate_status": "CANDIDATE"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {**result, "status": "UNRESOLVED", "errors": [str(exc)]}


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["candidate", "preflight", "stage", "decision", "sync"])
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--record", help="JSON path or - for stdin")
    parser.add_argument("--save", action="store_true", help="Save a batch TXT, an author choice or a scoped merge authorization")
    parser.add_argument("--unit", help="Unit to retrieve with decision --intent READ_ADOPTED")
    parser.add_argument("--intent")
    parser.add_argument("--section")
    parser.add_argument("--author-response")
    parser.add_argument("--author-prompt", help="Actual question when the author replies to a merge offer")
    parser.add_argument("--explicit-stage-request", default="")
    args = parser.parse_args(argv)
    root = Path(args.project_root).resolve()
    try:
        reading_decision = args.command == "decision" and args.intent == "READ_ADOPTED"
        authorizing = args.command == "decision" and args.intent == "AUTHORIZE_MERGE"
        choosing = args.command == "decision" and args.intent in {
            "APPROVE_CURRENT", "RETAIN_CURRENT", "BATCH", "PARTIAL", "DEFER", "REJECT"}
        if args.save and args.command != "candidate" and not (authorizing or choosing):
            raise ValueError("--save registers a batch TXT, author choice or a scoped merge authorization")
        if args.unit is not None and not reading_decision:
            raise ValueError("--unit is used to retrieve an adoption")
        if args.author_prompt is not None and (args.command != "decision" or args.intent != "AUTHORIZE_MERGE"):
            raise ValueError("A merge question can only accompany AUTHORIZE_MERGE")
        if reading_decision:
            if not args.unit or any((args.save, args.record, args.author_response, args.explicit_stage_request, args.section)):
                raise ValueError("Read a saved adoption by unit ID alone")
            result = read_adopted(root, args.unit)
        elif args.command in {"preflight", "stage"}:
            if any(value is not None for value in (args.intent, args.record, args.author_response)):
                raise ValueError("Project checks cannot register decisions or authorize exports")
            if args.command == "stage" and not args.section:
                raise ValueError("--section is required")
            errors = preflight(root)
            result = {"errors": errors, "next_action": "RESOLVE_PREFLIGHT" if errors else "CANDIDATE_TXT",
                      "authorizes_word_export": False}
            if args.command == "stage":
                result["stage_notes"] = check_stage(load_project(root), args.section, args.explicit_stage_request)
                result["author_stage_request"] = args.explicit_stage_request
        elif args.command == "decision" and args.intent == "MERGE_CONFIRMED":
            if args.record or args.author_response or args.explicit_stage_request or args.section:
                raise ValueError("Use the saved merge scope without replacement arguments")
            result = merge_confirmed(root)
        else:
            if not args.record:
                raise ValueError("--record is required")
            record = json.loads(sys.stdin.read() if args.record == "-" else resolve(args.record, root).read_text(encoding="utf-8-sig"))
            if not isinstance(record, dict):
                raise ValueError("Record must be a JSON object")
            if args.command == "candidate" and args.save:
                if any((args.intent, args.author_response, args.section, args.explicit_stage_request)):
                    raise ValueError("Saving a candidate does not record an author decision")
                result = save_candidate(root, record)
            elif args.command == "candidate":
                report = _validate_delivery(record, root)
                result = {"status": "CHECKED_ONLY", "errors": [], **report}
            elif args.command == "sync": result = sync_status(record, root)
            elif choosing and args.save:
                result = _save_live_decision(root, record, args.intent, args.author_response)
            elif authorizing and args.save:
                with _review_state_write(root) as commit:
                    result = authorize_merge(root, record, args.author_response, args.author_prompt)
                    if not result["errors"]:
                        proposed = result.pop("proposed_state")
                        commit(proposed)
                        if load_project(root)["revision"].get("merge_approval") != proposed["revision"]["merge_approval"]:
                            raise ValueError("Merge permission could not be read back")
                        result["status"] = "MERGE_AUTHORIZED"
            elif authorizing: result = authorize_merge(root, record, args.author_response, args.author_prompt)
            else: result = propose_decision(root, record, args.intent, args.author_response, args.explicit_stage_request)
        result.update(read_only=not args.save and "output" not in result, scientific_verification=False)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("errors") else 0
    except EvidenceRequired as exc:
        print(json.dumps(exc.result(), ensure_ascii=False))
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"errors": [str(exc)], "read_only": not args.save}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
