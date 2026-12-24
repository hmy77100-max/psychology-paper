from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET
from xml.parsers import expat
import zipfile

from candidate_ids import numbered_txts, standalone_suffix
from project_state import (PROFILE, extract_json_frontmatter, local_choices, local_workspace,
                           parse_frontmatter, render_json_frontmatter, standalone_journal)
from revision_check import (
    LABELS, _batch_path, _candidate_sections, _docx_text, _local_selection, _review_lock,
    _word_edits, passage_at_spans, resolve, text_of,
)
from workflow_guards import calculate_body_budget


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = PLUGIN_ROOT / "assets" / "project-template" / ".psychology-paper" / "PROJECT.md"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Initialize psychology-paper project state.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--manuscript", required=True)
    parser.add_argument("--extraction", help="Existing complete UTF-8 text, relative to the project root or absolute")
    parser.add_argument("--decisions", help="Existing scoped author decisions as JSON, or - for stdin")
    parser.add_argument("--mode", choices=["local-edit"], help="Explicitly initialize a local editing project")
    parser.add_argument("--journal")
    parser.add_argument("--body-limit", type=int)
    parser.add_argument("--body-unit")
    parser.add_argument("--body-counting-scope")
    parser.add_argument("--current-body-count", type=int)
    parser.add_argument("--confirm-create", action="store_true")
    return parser


def _whole_text(root, manuscript, source_data, extraction):
    """Return the exact bytes used for offsets, never a reconstructed or partial text."""
    if not manuscript.is_relative_to(root):
        raise ValueError("The source is outside this project")
    suffix = manuscript.suffix.lower()
    if extraction is not None:
        path = resolve(extraction, root)
    elif suffix == ".docx":
        path = (root / f"{manuscript.stem}_核对文本.txt").resolve()
    else:
        path = manuscript
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Expected an existing full text inside this project: {path}")
    data = source_data if path == manuscript else path.read_bytes()
    text = text_of(data)
    if suffix in {".txt", ".md", ".markdown"}:
        if text != text_of(source_data):
            raise ValueError("The supplied text differs from the complete source")
        # Text merges always use the authoritative file's own byte digest.
        return manuscript, source_data, text
    if suffix != ".docx":
        raise ValueError("Only TXT, Markdown and DOCX sources support automatic association")
    with zipfile.ZipFile(io.BytesIO(source_data)) as package:
        if package.namelist().count("word/document.xml") != 1:
            raise ValueError("Missing or ambiguous Word main document")
        # Use the same full paragraph and field mapping check as Word export.
        _word_edits(package.read("word/document.xml"), text, [])
    return path, data, text


def _span_options(text, start, end, *, first, last):
    # passage_at_spans strips only outer whitespace. The key must prove each offset.
    left, right = start, end
    while first and left > 0 and text[left - 1].isspace():
        left -= 1
    while last and right < len(text) and text[right].isspace():
        right += 1
    for a in range(start, left - 1, -1):
        for b in range(end, right + 1):
            yield [a, b]


def _recover_spans(text, original, identity, suffix):
    """Test exact occurrences against the old path/version/ranges key, including duplicates."""
    # A double newline may belong to one continuous range or separate distinct ranges.
    # Bound the search for repetitive text. Ambiguity must never trigger a best guess.
    pending = [(0, [])]
    attempts = 0
    while pending:
        offset, spans = pending.pop()
        cursor = spans[-1][1] if spans else 0
        end = len(original)
        while end > offset:
            fragment = original[offset:end]
            last = end == len(original)
            start = text.find(fragment, cursor)
            while start >= 0:
                for span in _span_options(text, start, start + len(fragment), first=not spans, last=last):
                    attempts += 1
                    if attempts > 10000:
                        raise ValueError("Too many possible source ranges; confirm the exact ranges manually")
                    found = spans + [span]
                    if not last:
                        pending.append((end + 2, found))
                    elif (standalone_suffix([*identity, found]) == suffix
                          and passage_at_spans(text, found) == original):
                        return found
                start = text.find(fragment, start + 1)
            end = original.rfind("\n\n", offset, end + 1)
    raise ValueError("Cannot verify the source path, version and ranges against the original passage")


def _word_snippet(text, original):
    """Translate a verified, single Word passage only when its position is unique."""
    start = text.find(original)
    if start < 0 or text.find(original, start + 1) >= 0:
        raise ValueError("The original Word passage is missing or ambiguous. Confirm its location")
    return [[start, start + len(original)]]


def _inherit_local(state, root, manuscript, source_data, extraction, saved=()):
    entries = numbered_txts(root)
    index = local_workspace(root)[1].get("candidates", {})
    counts = Counter(number for number, _ in entries)
    state["issued_candidate_ids"] = sorted(counts)
    candidates = [(number, path) for number, path in entries
                  if re.fullmatch(r"-candidate-[0-9a-f]{16}\.txt", path.name[5:])
                  and not index.get(path.name, {}).get("superseded_by")]
    if not candidates and extraction is None:
        if saved:
            raise ValueError("Missing local TXT for a recorded author decision")
        return

    flow = state["revision"]
    source_hash = state["source_sha256"]
    identity = [os.path.normcase(str(manuscript)), source_hash]
    try:
        computed = (bool(saved) and not extraction and manuscript.suffix.lower() == ".docx"
                    and not (root / f"{manuscript.stem}_核对文本.txt").exists())
        if computed:
            if not manuscript.is_relative_to(root):
                raise ValueError("The source is outside this project")
            text = _docx_text(source_data)
            base, data = manuscript, text.encode("utf-8")
        else:
            base, data, text = _whole_text(root, manuscript, source_data, extraction)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, ET.ParseError, expat.ExpatError) as exc:
        names = ", ".join(path.name for _, path in candidates) or "whole text"
        if saved:
            raise ValueError(f"Cannot import local decisions for {names}: {exc}") from exc
        print(f"Unbound {names}: {exc}. Check --extraction against the complete manuscript.", file=sys.stderr)
        return
    flow["merge_base"] = {
        "scope": "whole", "path": str(base), "sha256": hashlib.sha256(data).hexdigest(),
        "source_sha256": source_hash, "unit_spans": {},
    }
    if computed:
        flow["merge_base"]["computed_from"] = "word-paragraphs"
    recovered = []
    for number, path in candidates:
        try:
            if counts[number] > 1:
                raise ValueError("Multiple TXT files use this number")
            if (_batch_path(root, path.name) in {manuscript, base}
                    or not path.is_file() or path.stat().st_nlink != 1):
                raise ValueError("Expected an independent project TXT distinct from the source and extraction")
            mode, (original, _, _) = _candidate_sections(path.read_bytes())
            if standalone_suffix(["source_text", original]) == path.name[5:]:
                raise ValueError("Pasted text has no verified manuscript ranges")
            suffix = path.name[5:]
            word = manuscript.suffix.lower() == ".docx"
            entry = index.get(path.name)
            if (entry and resolve(entry["source"], root) == manuscript and entry["sha256"] == source_hash
                    and standalone_suffix([*identity, entry["spans"]]) == suffix
                    and entry["original"] == hashlib.sha256(original.encode()).hexdigest()
                    and passage_at_spans(text, entry["spans"]) == original):
                spans = entry["spans"]
            elif word and standalone_suffix([*identity, [[0, len(original)]]]) == suffix:
                # Older single-passage extractions start at zero, even in the middle of a file.
                spans = _word_snippet(text, original)
            else:
                try:
                    spans = _recover_spans(text, original, identity, suffix)
                except ValueError:
                    if not word or computed:
                        raise
                    # A complete verified extraction may use extra blank lines between paragraphs.
                    if len(_recover_spans(_docx_text(source_data), original, identity, suffix)) != 1:
                        raise
                    spans = _word_snippet(text, original)
            recovered.append((path, mode, spans))
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Unbound {path.name}: {exc}", file=sys.stderr)

    # Do not let directory order choose a winner between overlapping batches.
    for path, mode, spans in recovered:
        conflicts = [other.name for other, _, ranges in recovered if other != path
                     and any(a < d and c < b for a, b in spans for c, d in ranges)]
        if conflicts:
            if path.name in index or any(name in index for name in conflicts):
                raise ValueError(f"{path.name}: overlapping batches {', '.join(conflicts)}. "
                                 "Ask the author which to keep, then save that choice before intake.")
            print(f"Unbound {path.name}: source ranges overlap {', '.join(conflicts)}", file=sys.stderr)
            continue
        flow["merge_base"]["unit_spans"][path.stem] = spans
        flow["units"].append({
            "id": path.stem, "section": "local", "spans": spans,
            "function": "Review the existing local revision against its source passage.",
            "closure": "Keep all verified ranges of the original batch together.",
            "status": "PENDING", "inherited_local": True,
            "candidate_location": {"path": path.name, "heading": LABELS[mode][1]},
        })
    registered = {u["candidate_location"]["path"]: u for u in flow["units"]}
    for row in saved:
        unit = registered.get(row["path"])
        if not unit:
            raise ValueError(f"{row['path']}: cannot safely locate this saved choice in the manuscript")
        _local_selection(root, row)
        unit.update(status=row["status"], live_choice=True, author_response=row["author_response"],
                    source_sha256=source_hash)


def _inherit_decisions(state, root, source):
    """Only a recorded reply bound to the exact local batch can carry a choice forward."""
    raw = sys.stdin.read() if source == "-" else resolve(source, root).read_text("utf-8-sig")
    choices = json.loads(raw)
    if isinstance(choices, dict):
        choices = choices.get("approved_decisions")
    if not isinstance(choices, list):
        raise ValueError("Expected an array of prior author decisions")
    local = {resolve(u["candidate_location"]["path"], root): u for u in state["revision"]["units"]}
    seen = set()
    for choice in choices:
        if not isinstance(choice, dict) or choice.get("status") == "SUPERSEDED":
            continue
        path = choice.get("path")
        if not path:
            continue
        file = resolve(path, root)
        entry = local.get(file)
        if entry is None:
            print(f"Unbound decision: {path}", file=sys.stderr)
            continue
        status, words = choice.get("status"), choice.get("author_response")
        if entry.get("live_choice") and file not in seen:
            if (choice.get("source") != "user" or status != entry["status"]
                    or choice.get("decision_status", status) != status):
                raise ValueError(f"Conflicting choices for {path}; review this passage before project creation")
            continue
        if (file in seen or choice.get("source") != "user" or status not in ("APPROVED", "RETAINED")
                or not isinstance(words, str) or not words.strip()
                or choice.get("decision_status", status) != status
                or choice.get("sha256") != hashlib.sha256(file.read_bytes()).hexdigest()):
            for key in ("author_response", "source_sha256", "live_choice"):
                entry.pop(key, None)
            entry["status"] = "PENDING"
            print(f"Verify the author decision for {path}", file=sys.stderr)
        else:
            entry.update(status=status, live_choice=True, author_response=words, source_sha256=state["source_sha256"])
        seen.add(file)


def _prepare_project(project_root, manuscript, *, mode=None, journal=None, budget=None,
                     extraction=None, decisions=None):
    """Build the same project for explicit intake and a first authorized local merge."""
    state, body = extract_json_frontmatter(TEMPLATE)
    state["project_root"] = str(project_root)
    state["authoritative_manuscript"] = str(manuscript)
    source_data = manuscript.read_bytes()
    state["source_sha256"] = hashlib.sha256(source_data).hexdigest()
    if mode:
        state["mode"] = mode
    state["sources"] = [
        {
            "id": "current-manuscript",
            "path": str(manuscript),
            "role": "AUTHORITATIVE",
        }
    ]
    if journal:
        state["journal"] = {"name": journal, "status": "USER_CONFIRMED"}
    if budget is not None:
        state["body_budget"] = budget
    directory = project_root / ".psychology-paper"
    inherited = standalone_journal(project_root) if directory.exists() else None
    saved = local_choices(project_root)[1] if directory.exists() else []
    _inherit_local(state, project_root, manuscript, source_data, extraction, saved)
    if decisions:
        _inherit_decisions(state, project_root, decisions)
    if inherited:
        if journal and journal != inherited["journal_name"]:
            raise ValueError("Target journal conflicts with the approved profile")
        state["journal"] = {"name": inherited["journal_name"], "status": "USER_CONFIRMED"}
        state["optional_state_files"]["journal_profile"] = ".psychology-paper/" + PROFILE
    return state, body, inherited, saved


def _publish_project(state_path, state, body, inherited):
    """Publish a checked intake under the candidate lock, preserving any journal profile."""
    directory = state_path.parent
    directory.mkdir(exist_ok=True)
    from analysis_registry import atomic_write, Conflict
    try:
        if inherited:
            profile = directory / PROFILE
            prior = profile.read_bytes()
            original = prior.decode("utf-8")
            header, text = parse_frontmatter(original, profile)
            if header != inherited:
                raise ValueError("Journal profile changed during project creation")
            # Preserve the reviewed Markdown, whitespace and newline convention.
            front = original[:len(original)-len(text)]
            updated = re.sub(r'("scope"\s*:\s*)"standalone"', r'\1"project"', front, count=1) + text
            if parse_frontmatter(updated, profile)[0] != dict(header, scope="project"):
                raise ValueError("Cannot mark this profile as project-owned")
            atomic_write(profile, updated, prior)
        try:
            atomic_write(state_path, render_json_frontmatter(state, body), None)
        except (OSError, Conflict):
            if inherited:
                atomic_write(profile, original, updated.encode())
            raise
    except Conflict as exc:
        raise ValueError("Project changed during creation") from exc


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.confirm_create:
        print("--confirm-create is required", file=sys.stderr)
        return 2

    project_root = Path(args.project_root).expanduser().resolve()
    manuscript = Path(args.manuscript).expanduser().resolve()
    if not project_root.is_dir():
        print(f"Project root is not a directory: {project_root}", file=sys.stderr)
        return 2
    if not manuscript.is_file():
        print(f"Manuscript is not a file: {manuscript}", file=sys.stderr)
        return 2

    state_path = project_root / ".psychology-paper" / "PROJECT.md"
    if state_path.exists():
        print(f"Project state already exists: {state_path}", file=sys.stderr)
        return 3

    body_budget = None
    budget_values = (
        args.body_limit,
        args.body_unit,
        args.body_counting_scope,
        args.current_body_count,
    )
    if any(value is not None for value in budget_values):
        if any(value is None for value in budget_values):
            print(
                "body budget requires --body-limit, --body-unit, "
                "--body-counting-scope, and --current-body-count",
                file=sys.stderr,
            )
            return 2
        try:
            budget = calculate_body_budget(
                limit=args.body_limit,
                current=args.current_body_count,
                replaced=0,
                candidate=0,
                unit=args.body_unit,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        body_budget = {
            "limit": budget.limit,
            "unit": budget.unit,
            "counting_scope": args.body_counting_scope,
            "current": budget.current,
            "status": budget.status,
        }

    try:
        with _review_lock(project_root / ".pp-candidate.lock"):
            state, body, inherited, _ = _prepare_project(
                project_root, manuscript, mode=args.mode, journal=args.journal, budget=body_budget,
                extraction=args.extraction, decisions=args.decisions)
            _publish_project(state_path, state, body, inherited)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Created {state_path}")
    for unit in state["revision"]["units"]:
        if unit.get("inherited_local"):
            print(f"{unit['id']}: {unit['status']} ({unit['candidate_location']['path']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
