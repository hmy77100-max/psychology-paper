"""Delivery checks and temporary tracking for passage-specific lookups.

This module does not retrieve sources, verify their content, or decide whether
the author's scientific interpretation is correct.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

STATUSES = (
    "ALIGNED", "BOUNDED", "CONDITIONAL", "UNRESOLVED",
    "CONTRADICTED", "OUTSIDE_EVIDENCE",
)
ACCESS_LEVELS = ("full_text", "excerpt", "abstract", "snippet", "unavailable")
RELATIONS = ("supports", "challenges", "qualifies", "context", "unresolved")
NOTE_FIELDS = (
    "issue_id", "question", "manuscript_location", "search_note",
    "counterevidence", "conclusion", "coverage_limit", "stop_reason",
)


def validate_record(record: object) -> dict:
    """Check provenance fields only; never mutate input or infer source truth."""
    errors: list[str] = []
    limitations = [
        "Record completeness is not scientific verification. Source existence, "
        "content, applicability and conclusions still require model/author review."
    ]

    def required_text(value: object, name: str) -> None:
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{name}: non-empty text required")

    if not isinstance(record, dict):
        errors.append("record: object required")
    else:
        for field in NOTE_FIELDS:
            required_text(record.get(field), field)
        if record.get("evidence_status") not in STATUSES:
            errors.append("evidence_status: unknown status")

        sources = record.get("sources")
        if not isinstance(sources, list):
            errors.append("sources: list required")
        else:
            if not sources:
                limitations.append("No external sources recorded; external verification is not established.")
            seen: set[str] = set()
            for index, source in enumerate(sources):
                prefix = f"sources[{index}]"
                if not isinstance(source, dict):
                    errors.append(f"{prefix}: object required")
                    continue
                for field in ("source_id", "reference", "applicability"):
                    required_text(source.get(field), f"{prefix}.{field}")
                source_id = source.get("source_id")
                if isinstance(source_id, str) and source_id.strip():
                    normalized_id = source_id.strip()
                    if normalized_id in seen:
                        errors.append(f"{prefix}.source_id: duplicate identifier")
                    seen.add(normalized_id)

                access = source.get("access_level")
                if access not in ACCESS_LEVELS:
                    errors.append(f"{prefix}.access_level: unknown access level")
                if source.get("relation") not in RELATIONS:
                    errors.append(f"{prefix}.relation: unknown relation")
                if access == "unavailable":
                    # An access failure cannot supply inspected source content.
                    for field in ("locator", "observed_support"):
                        if source.get(field) != "":
                            errors.append(f"{prefix}.{field}: must be empty for unavailable source")
                else:
                    for field in ("locator", "observed_support"):
                        required_text(source.get(field), f"{prefix}.{field}")
                if access in ACCESS_LEVELS and access != "full_text":
                    limitations.append(f"{prefix}: {access} access; do not claim full-text verification.")

    return {
        "record_complete": not errors,
        "scientific_verification": False,
        "errors": errors,
        "limitations": limitations,
    }


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _in_text(passage, text):
    return " ".join(passage.split()) in " ".join(text.split())


_ABSTRACT_NOTICE = re.compile(
    r"摘要级别支持\s*[,，;；]\s*全文未取得|Abstract-level support\s*[,，;；]\s*full text not obtained",
    re.IGNORECASE,
)
_ABSTRACT_LABEL = re.compile(r"(?<![\w-])(?:摘要|Abstract)(?![\w-])", re.IGNORECASE)


def _shown_in_notes(source, field, notes):
    value = source[field]
    if field == "locator" and _ABSTRACT_LABEL.fullmatch(value.strip()):
        # A disclosure names the access level, not the location of the quote.
        return bool(_ABSTRACT_LABEL.search(_ABSTRACT_NOTICE.sub(" ", notes)))
    return _in_text(value, notes)


def _paper(value):
    """Normalize DOI resolvers and versioned preprints, preserving case in ordinary URL paths."""
    from literature_query import arxiv_identifier, normalize_doi
    value = value.strip()
    lower = value.lower()
    if lower.startswith(("arxiv:", "https://arxiv.org/abs/", "http://arxiv.org/abs/")):
        try:
            base, version = arxiv_identifier(value)
            return "arxiv:" + base.lower() + version
        except ValueError:
            return value
    if lower.startswith(("pmid:", "pmcid:")):
        return lower
    try:
        return normalize_doi(value).casefold()
    except ValueError:
        return value


def host_paper(value):
    """Normalize explicit public identifiers only. Do not guess a DOI from a title."""
    from urllib.parse import urlsplit, unquote
    value = value.strip()
    if not value.lower().startswith(("http://", "https://")):
        return _paper(value)
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower()
    except ValueError:
        return ""
    path = unquote(url.path).rstrip("/")
    if host == "pubmed.ncbi.nlm.nih.gov" and path[1:].isdigit():
        return "pmid:" + path[1:]
    if host in {"pmc.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov"}:
        match = re.fullmatch(r"/(?:pmc/)?articles/(PMC\d+)", path, re.I)
        if match:
            return "pmcid:" + match[1].lower()
    if host in {"doi.org", "dx.doi.org", "link.springer.com", "www.frontiersin.org", "frontiersin.org"}:
        match = re.search(r"/(10\.\d{4,9}/\S+)", path, re.I)
        if match:
            doi = match[1]
            if host == "link.springer.com" and path.startswith("/content/pdf/"):
                doi = doi.removesuffix(".pdf")
            if host.endswith("frontiersin.org"):
                doi = doi.removesuffix("/full").removesuffix("/abstract")
            return _paper(doi)
    if host == "arxiv.org" and path.startswith(("/abs/", "/pdf/")):
        return _paper("arxiv:" + path[5:].removesuffix(".pdf"))
    # Opaque PDF addresses are only useful as an exact match, never a reason to block.
    from hashlib import sha256
    return "url:" + sha256((host + url.path).encode()).hexdigest()


def _host_check(key, sources, notes, report, questions):
    """Only the managed caller supplies a scoped, reduced observation of public web opens."""
    import os
    raw = os.environ.get("PP_HOST_REVIEW")
    if not raw or not key:
        return []
    bad = ["Invalid managed observation. Rebuild it from public web events for this passage."]
    try:
        data = json.loads(raw)
    except ValueError:
        return bad
    if not isinstance(data, dict) or not re.fullmatch("[a-f0-9]{64}", str(data.get("passage_key", ""))):
        return bad
    if data["passage_key"] != key:
        return []
    fields = ("search_rows", "unavailable", "uncertain")
    opened = data.get("opened")
    if (not isinstance(opened, list) or not isinstance(data.get("partial"), bool)
            or any(type(data.get(k)) is not int or data[k] < 0 for k in fields)
            or any(not isinstance(p, str) or not re.fullmatch(
                r"(?:pmid:\d+|pmcid:pmc\d+|arxiv:[a-z0-9./-]+|10\.\d{4,9}/[-._;()/:a-z0-9]+|url:[a-f0-9]{64})", p)
                   for p in opened)):
        return bad
    remaining = set(opened)
    errors = []
    for source in sources:
        if source["access_level"] == "snippet":
            continue
        ids = {host_paper(pid) for pid in (source["reference"], source.get("paper_id")) if _text(pid)}
        if remaining.isdisjoint(ids):
            continue
        families = [p.partition(":")[0] for p in ids if p.startswith(("pmid:", "pmcid:", "arxiv:"))]
        if len(set(families)) != len(families):
            errors.append(f"{source['source_id']}: conflicting paper identifiers for this opened source")
            continue
        if source["relation"] in ("context", "unresolved"):
            required = ["reference", "applicability"]
            if source["access_level"] != "unavailable":
                required += ["locator", "observed_support"]
            if not all(_shown_in_notes(source, k, notes) for k in required):
                errors.append(f"{source['source_id']}: show the source, evidence or access limit and why it was set aside")
                continue
        remaining -= ids
    missing = sorted(p for p in remaining if not p.startswith("url:"))
    report["host_review"] = {**{k: data[k] for k in fields}, "matched": len(set(opened)) - len(remaining),
                             "unresolved_links": len(remaining) - len(missing), "missing": missing}
    report.setdefault("retrieval_scope", {})["host_coverage"] = "partial" if data["partial"] else "observed_opens"
    if missing:
        report["host_review"]["questions"] = questions
        errors.append("Review these opened papers for the current passage: " + ", ".join(missing)
                      + ". Add the source, original passage and locator to the relevant question, or explain "
                        "why it is unrelated or inaccessible. Do not cite it just because it was opened.")
    return errors


def bind_passage(root, original):
    """Issue a temporary local lookup key. No manuscript bytes go to the query process."""
    if not _text(original):
        raise ValueError("Expected original passage on local stdin")
    return passage_papers(root, original, register=[], bind=True)[0]


def passage_papers(root, original=None, *, register=None, issue=None, polished_batch=None,
                   completed=None, passage_key=None, bind=False):
    """Keep paper and optional question digests in the same expiring passage scope."""
    from load_skill_resources import _digest, _scope_store
    context, path = _scope_store(root)
    if passage_key is not None:
        if original is not None or bind or not isinstance(passage_key, str) or not re.fullmatch("[a-f0-9]{64}", passage_key):
            raise ValueError("Invalid local passage binding")
        key = passage_key
    else:
        key = _digest(context, " ".join(original.split()))
    binding = _digest(context, "passage-binding")
    bad_key = "Unknown or expired local passage key. Bind the passage in this session and project."
    now = int(time.time())
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Unexpected temporary scope path")
    if passage_key is not None and not path.exists():
        raise ValueError(bad_key)
    if register is None and not path.exists():
        return key, set()
    if register is not None:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    mode = "rw" if completed is not None else "ro" if register is None else "rwc"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        if passage_key is not None:
            if (not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reading_scope'").fetchone()
                    or not db.execute("SELECT 1 FROM reading_scope WHERE passage=? AND paper=? AND expires>?",
                                      (binding, key, now)).fetchone()):
                raise ValueError(bad_key)
        if register is not None:
            db.execute("CREATE TABLE IF NOT EXISTS reading_scope (passage TEXT, paper TEXT, "
                       "expires INTEGER, PRIMARY KEY(passage,paper)) WITHOUT ROWID")
            db.execute("DELETE FROM reading_scope WHERE expires<=?", (now,))
            if bind:
                db.execute("INSERT OR REPLACE INTO reading_scope VALUES (?,?,?)", (binding, key, now + 86400))
                return key, set()
            entries = {_digest(key, _paper(p)) for p in register}
            if issue:
                entries.add("issue:" + _digest(key, issue.strip()))
            # A fresh lookup reopens the item, even if it returns the same paper.
            db.executemany("DELETE FROM reading_scope WHERE passage=? AND paper=?",
                           [(_digest(key, "checked"), entry) for entry in entries])
            db.executemany("INSERT OR REPLACE INTO reading_scope VALUES (?,?,?)",
                           [(key, entry, now + 86400) for entry in entries])
            return
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reading_scope'").fetchone():
            return key, set()
        pending = {row[0] for row in db.execute("SELECT paper FROM reading_scope "
                                              "WHERE passage=? AND expires>?", (key, now))}
        if pending and polished_batch:
            checked = _digest(key, "checked")
            if completed is not None:
                db.executemany("INSERT OR REPLACE INTO reading_scope VALUES (?,?,?)",
                               [(checked, entry, now + 86400) for entry in pending & completed])
            else:
                pending.difference_update(row[0] for row in db.execute(
                    "SELECT paper FROM reading_scope WHERE passage=? AND expires>?", (checked, now)))
        return key, pending


def _search_errors(note, notes, revised, tracked, *, multiple=False):
    """Account for the window returned for this issue, including unused and inaccessible papers."""
    search = note.get("search")
    sources = note["sources"]
    errors = []
    hits = []
    if search is None and (note.get("action") == "search" or
                           (note.get("action") == "read" and revised is not None and not tracked)):
        return ["Supply search with source, query, status and hits for new retrieval. "
                "Use reuse for author-provided or previously verified papers."]
    if search is not None:
        if (not isinstance(search, dict) or search.get("status") not in ("not_found", "candidates", "access_failed")
                or not all(_text(search.get(k)) for k in ("source", "query"))):
            return ["Supply the index, query and actual outcome; record lookup failures as access limits"]
        if search["status"] == "candidates":
            hits = search.get("hits")
            if not isinstance(hits, list) or not hits or not all(_text(h) for h in hits):
                return ["search.hits must list all returned paper identifiers, including unused papers"]
        elif search["status"] == "access_failed":
            if (note.get("action") != "blocked" or note.get("barrier") != "access"
                    or search.get("hits") or sources):
                return ["Use access_failed only for a blocked lookup before results. Account for returned papers separately."]
        elif search.get("hits") or note.get("action") != "search":
            return ["not_found is for searches with no hits and no claim of direct support"]
    if revised is not None and (search is not None or (tracked and note.get("action") != "internal")
                                or (multiple and note.get("action") == "reuse")):
        span = note.get("revised_span")
        if not _text(span) or not _in_text(span, revised):
            errors.append("Quote the resulting sentence in revised_span from the revised body")
    existing = set()
    for source in sources:
        sid, level = source["source_id"], source["access_level"]
        pid = source.get("paper_id", source["reference"])
        if not _text(pid):
            errors.append(f"{sid}: missing paper identifier")
            continue
        ref = source["reference"].strip()
        if ref.casefold().startswith(("10.", "doi:", "https://doi.org/", "arxiv:", "https://arxiv.org/abs/")):
            if _paper(ref) != _paper(pid):
                errors.append(f"{sid}: paper_id conflicts with the cited DOI or version")
        existing.add(_paper(pid))
        if level == "snippet":
            errors.append(f"{sid}: open the original passage or author abstract; a search snippet is unread")
        elif level == "unavailable":
            if (source["relation"] != "unresolved" or not _in_text(source["reference"], notes)
                    or not _in_text(source["applicability"], notes)):
                errors.append(f"{sid}: show the inaccessible reference and reason in notes; mark unresolved")
        elif level == "abstract" and not _ABSTRACT_NOTICE.search(notes):
            errors.append(f"{sid}: disclose abstract-only access in the candidate notes")
    for pid in sorted({_paper(h) for h in hits} - existing):
        errors.append(f"{pid}: missing paper review; inspect the source or identify the access barrier")
    return errors


def _barrier_errors(note, external):
    """Check the reported obstacle for this issue, not the availability of the network."""
    barrier = note.get("barrier")
    if barrier in ("offline", "authorization"):
        return []
    if barrier == "missing_material":
        if external:
            return ["This question requires external evidence. Reuse a checked source or search public "
                    "terms within authorization. Record no hits with search/not_found, or report an "
                    "actual access, offline or authorization barrier. A missing attachment is insufficient."]
        item = note.get("author_material")
        if _text(item) and _in_text(item, note["coverage_limit"]):
            return []
        return ["For public literature, search by available authors, years or concepts within the authorized "
                "scope. A missing PDF or bibliography alone does not prevent lookup. For author-only records, "
                "name the specific author_material in coverage_limit."]
    if barrier == "access":
        # _search_errors checks the actual fields and any returned papers.
        if note.get("search") is not None or any(
                s["access_level"] == "unavailable" and s["reference"].strip().casefold() != "original"
                for s in note["sources"]):
            return []
        return ["Report the attempted search (source, query, status=access_failed) or the inaccessible "
                "reference and reason. Use offline or authorization if a lookup was not permitted."]
    return ["Identify the actual access, authorization, offline or missing_material barrier"]


def reading_coverage(record):
    """Count distinct submitted paper versions by best available access, not by citations."""
    labels = ("inspected", "abstract_only", "unavailable")
    levels = {"full_text": 0, "excerpt": 0, "abstract": 1, "unavailable": 2}
    seen = {}
    for note in record.get("evidence_review", []):
        if note["action"] == "internal":
            continue
        for source in note["sources"]:
            key = _paper(source.get("paper_id", source["reference"]))
            seen[key] = min(seen.get(key, 2), levels[source["access_level"]])
    return {label: sum(level == i for level in seen.values()) for i, label in enumerate(labels)}


def _action_errors(note, original, notes, external):
    """Apply delivery requirements only. A complete audit note can still be open."""
    action = note.get("action")
    sources = note["sources"]
    if action == "internal":
        if external:
            return ["An external evidence question cannot be settled from the manuscript alone. "
                    "Reuse inspected sources or search public literature within the authorized scope."]
        if not sources or not all(s["reference"] == "original" and s["access_level"] == "excerpt"
                                  and _in_text(s["observed_support"], original) for s in sources):
            return ["Identify the inspected excerpt of the actual original passage"]
        return []
    errors = []
    # A citation or a search limit can appear verbatim in the notes while
    # leaving the recommendation in a private record. Check each issue once.
    recommendation = note["conclusion"]
    evidence = [note["coverage_limit"]]
    evidence.extend(s[key] for s in sources for key in ("reference", "locator", "observed_support"))
    if not _in_text(recommendation, notes) or any(_in_text(recommendation, item) for item in evidence):
        errors.append("Show the conclusion in the candidate notes: recommend what to keep or change "
                      "in this passage and explain why, beyond the quotation or access limit")
    if action in ("search", "blocked"):
        if note["evidence_status"] != "UNRESOLVED" or not _in_text(note["coverage_limit"], notes):
            errors.append("Keep the issue UNRESOLVED and show the coverage_limit in the candidate notes")
        if action == "blocked":
            return errors + _barrier_errors(note, external)
        search = note.get("search")
        if not isinstance(search, dict) or search.get("status") == "not_found":
            return errors
    elif action not in ("read", "reuse"):
        return ["Provide a reviewed passage, actual search outcome or concrete access limit"]
    inspected = [s for s in sources if s["reference"].strip().casefold() != "original"
                 and s["access_level"] in ("full_text", "excerpt", "abstract")
                 and (action == "search" or s["relation"] in ("supports", "qualifies", "challenges"))]
    if not inspected:
        return errors + ["Inspect a source addressing this question; metadata and search snippets do not suffice"]
    for source in inspected:
        for key in ("reference", "locator", "observed_support"):
            if not _shown_in_notes(source, key, notes):
                errors.append(f"{source['source_id']}: show {key} in the candidate notes")
    return errors


_SENTENCE_END = re.compile(
    r"(?<=[。！？!?])\s*|\n+|(?<!\bet al\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\b[A-Z]\.)(?<=\.)\s+"
)


# Compare visible author/year markers, never infer a DOI, a theory or scientific support.
# Numeric references and ambiguous free-standing years have no stable identity here.
_YEAR = r"(?:1[5-9]|20)\d{2}[a-z]?"
_YEARS = rf"{_YEAR}(?:\s*[,，]\s*{_YEAR})*"
# A surname can start with one or more particles, including after a group
# separator. Do not treat arbitrary prose before a capital as part of a name.
_PARTICLE = r"(?:da|das|de|del|della|den|der|des|di|do|dos|du|la|le|los|ten|ter|van|von|zu|zur)"
_LATIN = rf"(?:(?<![A-Za-zÀ-ÿ])(?:(?i:{_PARTICLE})\s+){{1,3}})?[A-ZÀ-Þ][A-Za-zÀ-ÿ'’\-]+"
_HAN = r"[\u4e00-\u9fff]{1,4}?"
_NAME = rf"(?:{_LATIN}|{_HAN})"
_LIST_SEP = r"\s*、\s*"
# A Chinese list prefix before a Latin citation often belongs to the prose.
_NAMES = rf"(?:{_LATIN}(?:{_LIST_SEP}{_LATIN})*|{_HAN}(?:{_LIST_SEP}{_HAN})*)"
_JOIN = r"(?:\s+(?i:and)\s+|\s*[&＆和与]\s*)"
_ETAL = r"(?:\s+(?i:et\s+al)\.?|\s*等人?)"
_AUTHORS = rf"{_NAMES}(?:{_JOIN}{_NAME})?(?:{_ETAL})?"
_MARKER = re.compile(
    rf"(?P<narr>{_AUTHORS})\s*[(（]\s*(?P<years>{_YEARS})\s*[）)]"
    rf"|(?:^|(?<=[(（;；]))\s*(?:(?:e\.g\.,|see also|see)\s+|(?:如|例如|参见)\s*(?={_LATIN}))?"
    rf"(?P<paren>{_AUTHORS})\s*[,，]\s*(?P<group>{_YEARS})(?=\s*[,，;；)）]|$)"
)


def _markers(text):
    """Keep occurrences in reading order so repeated mentions can be compared."""
    found = {}
    for match in _MARKER.finditer(text):
        author = match["narr"] or match["paren"]
        if match["narr"] and author.isupper():
            continue  # software, task and instrument labels with a year
        # Do not swallow Chinese prose preceding a surname or a year in brackets.
        if re.fullmatch(r"[\u4e00-\u9fff、\s]+", author):
            if match["narr"]:
                if match.start() and text[match.start()-1].isalpha():
                    continue
                author = re.sub(r"^(?:根据|参见|沿用|采用|参考|例如|依据)", "", author)
                if match.start() and text[match.start()-1] in ")）":
                    author = re.sub(r"^[和与]", "", author)
            # A bare enumeration before a year may just be a list of measures.
            if (match["narr"] or "、" in author) and not re.search(r"等人?$|[和与]", author):
                continue
        author = re.sub(_ETAL + "$", " et al.", author)
        # Preserve every displayed surname, including disambiguating coauthors
        # before 等. Normalize separators identically for both citation forms.
        author = re.sub(rf"{_LIST_SEP}|{_JOIN}", " & ", " ".join(author.split()))
        for year in re.findall(_YEAR, match["years"] or match["group"]):
            found.setdefault(f"{author} {year}", []).append(match)
    return found


def _changes(before, after):
    fewer = {k: [len(v), len(after[k])] for k, v in before.items() if k in after and len(v) > len(after[k])}
    return {**({"fewer_mentions": fewer} if fewer else {}),
            "retained": [k for k in before if k in after],
            "added": [k for k in after if k not in before],
            "removed": [k for k in before if k not in after]}


def citation_changes(original, revised):
    return _changes(_markers(original), _markers(revised))


def _unchanged_claim(match, revised):
    """Compare the surrounding sentence after stripping the whole reference group."""
    start, end = match.span()
    if match["paren"]:
        text = match.string
        opening = max(text.rfind("(", 0, start), text.rfind("（", 0, start))
        closing = re.match(r"[^()（）\n]*[)）]", text[end:])
        if opening >= 0 and closing and not re.search(r"[)）\n]", text[opening:start]):
            start, end = opening, end + closing.end()
    left = _SENTENCE_END.split(match.string[:start])[-1].rstrip()
    right = _SENTENCE_END.split(match.string[end:])[0].lstrip()
    claim = (left + right).strip(" ，,。.!?！？")
    return len(claim) >= 6 and _in_text(claim, revised)


def _change_errors(checks, original, revised, notes, report):
    before, after = _markers(original), _markers(revised)
    diff = _changes(before, after)
    if before or after:
        report["citation_changes"] = diff
    errors, linked, decisions = [], set(), set()
    mentioned = _markers(notes) if diff["removed"] else {}
    for note in checks:
        uses = note.get("citation_use") or []
        groups = {}
        for use in uses:
            keys = frozenset(_markers(use["citation"].strip()))
            linked.update(keys)
            if len(keys) > 1 and keys.intersection(diff["added"]):
                groups.setdefault(keys, set()).add(use["source_id"])
        for keys, sources in groups.items():
            if len(sources) < len(keys):
                errors.append("Grouped citation_use needs a separate checked source for each work. "
                              "Use each author's own citation fragment.")
        removed = note.get("removed_citations", {})
        if not isinstance(removed, dict):
            errors.append("removed_citations must map old author-year labels to decisions")
            continue
        for key, decision in removed.items():
            if key not in diff["removed"] or key in decisions:
                errors.append(f"{key}: not a missing marker or already addressed")
                continue
            decisions.add(key)
            if (key not in mentioned and key not in notes) or not _in_text(note["conclusion"], notes):
                errors.append(f"{key}: name the old citation and show the reason in the notes")
            if decision == "dropped":
                if any(_unchanged_claim(m, revised) for m in before[key]):
                    errors.append(f"{key}: unchanged claim. Restore its citation, link a replacement or mark open")
            elif decision == "replaced" and uses:
                continue  # the same issue's local claim and sources were checked by _citation_errors
            elif (decision == "open" and note["evidence_status"] == "UNRESOLVED"
                  and _in_text(note["coverage_limit"], notes)):
                continue
            else:
                errors.append(f"{key}: dropped requires deleting the claim, replaced needs citation_use, "
                              "open needs UNRESOLVED and a visible coverage_limit")
    for key in diff["added"]:
        if key not in linked:
            errors.append(f"{key}: new citation needs a checked citation_use at its claim")
    missing = [k for k in diff["removed"] if k not in decisions]
    if missing:
        errors.append("Missing from revised body: " + ", ".join(missing) +
                      ". Does the argument still rely on each source? Restore it or explain the change "
                      "in the notes and use removed_citations on the relevant evidence_review item.")
    return errors


def _citation_errors(note, revised):
    """Map proposed in-text uses to the inspected sources of this issue."""
    uses = note.get("citation_use")
    if note.get("action") not in ("read", "reuse"):
        return ["Use read or reuse for a citation_use from an inspected work"] if uses else []
    if not isinstance(uses, list):
        return ["Supply citation_use with source_id, exact claim and citation from the revised body. "
                "For notes-only evidence use [] and explain the choice in conclusion."]
    if not uses:
        return []
    span = note.get("revised_span")
    if not _text(span) or not _in_text(span, revised):
        return ["citation_use needs the cited sentence(s) from the revised body in revised_span"]
    inspected = {s["source_id"] for s in note["sources"]
                 if s["reference"].strip().casefold() != "original"
                 and s["access_level"] in ("full_text", "excerpt", "abstract")
                 and s["relation"] in ("supports", "qualifies", "challenges")}
    sentences = [" ".join(s.split()) for s in _SENTENCE_END.split(span) if s.strip()]
    errors = []
    for index, use in enumerate(uses):
        label = f"citation_use[{index}]"
        if not isinstance(use, dict) or not _text(use.get("source_id")) or use["source_id"] not in inspected:
            errors.append(f"{label}: identify an inspected source_id for this issue")
            continue
        claim = use.get("claim", span if len(sentences) == 1 else None)
        citation = use.get("citation")
        if not _text(claim) or not _text(citation):
            errors.append(f"{label}: supply the claim fragment and its in-text citation")
            continue
        claim, citation = " ".join(claim.split()), " ".join(citation.split())
        if (claim in citation or not any(ch.isalnum() for ch in claim.replace(citation, ""))
                or not any(claim in s and citation in s for s in sentences)):
            errors.append(f"{label} ({use['source_id']}): place the claim and its exact citation together "
                          "in a sentence of revised_span. Check the revised body, not the notes.")
    return errors


def _support_and_advice(note):
    """Detect relabelled evidence, allowing one study to support distinct inferences."""
    passages = frozenset((_paper(s["reference"]), " ".join(s["observed_support"].split()))
                         for s in note["sources"] if s["relation"] in ("supports", "qualifies", "challenges"))
    return passages, " ".join(note["conclusion"].split())


def check_candidate(record: dict, *, original: str, notes: str, planned=None, project_root=None,
                    revised=None, checked_items=None, report=None) -> list[str]:
    """Review one new delivery. Never infer an author's intent from keywords."""
    expected = set()
    for obj in (planned or {}, record.get("unit", {}), record):
        ids = obj.get("evidence_issues", [])
        if not isinstance(ids, list) or not all(_text(i) for i in ids):
            return ["evidence_issues must list the external questions by issue_id"]
        expected.update(i.strip() for i in ids)
    try:
        polish = str(record.get("language_entry", "")).startswith("confirmed-polish:") and "evidence_review" not in record
        key, pending = passage_papers(project_root, original, polished_batch=polish) if project_root is not None else ("", set())
        if checked_items is not None:
            checked_items.update(pending)
    except (sqlite3.Error, OSError) as exc:
        return [f"Unable to check the passage's paper list: {exc}"]
    host_sources, host_questions = [], []
    if report is None:
        report = {}
    if not pending and not expected and "evidence_review" not in record and _text(record.get("language_only_request")):
        from load_skill_resources import matches_language_entry
        if matches_language_entry(record, project_root):
            return _host_check(key, [], notes, report, [])
        return ["Missing or mismatched language_entry for this request and workspace. "
                "For ordinary revision, complete evidence_review before delivery."]
    checks = record.get("evidence_review")
    if not isinstance(checks, list) or not checks:
        missing = ", ".join(sorted(expected)) or record.get("unit", {}).get("id", "current passage")
        return [f"{missing}: evidence_review required before delivery; check the source or record the actual limit",
                *_host_check(key, [], notes, report, [])]
    seen, errors, used = set(), [], {}
    queries = {entry for entry in pending if entry.startswith("issue:")}
    pending -= queries
    registered = len(pending)
    tracked = bool(pending)
    if tracked or queries:
        from load_skill_resources import _digest
    for index, note in enumerate(checks):
        result = validate_record(note)
        if result["errors"]:
            errors.extend(f"evidence_review[{index}]: {error}" for error in result["errors"])
            continue
        issue = note["issue_id"].strip()
        if issue in seen:
            errors.append(f"{issue}: duplicate evidence review")
            continue
        seen.add(issue)
        query_key = "issue:" + _digest(key, issue) if queries else None
        scoped = query_key in queries
        if scoped:
            queries.remove(query_key)
        if note.get("action") in ("read", "reuse"):
            if revised is not None and issue not in expected:
                errors.append(f"{issue}: list external question IDs in evidence_issues. What warrants the "
                              "author's next claim? If checking existing citations leaves that step open, "
                              "investigate it separately and include its own issue_id before delivery.")
            signature = _support_and_advice(note)
            if signature in used:
                errors.append(f"{issue}: same evidence and recommendation as {used[signature]}. "
                              "Explain what specifically warrants this step, investigate it or report the gap.")
            used[signature] = issue
        if note.get("action") in ("read", "reuse", "search", "blocked"):
            host_sources.extend(note["sources"])
            host_questions.append({"issue_id": issue, "question": note["question"]})
        if tracked and note.get("action") != "internal":
            for source in note["sources"]:
                pid = source.get("paper_id", source["reference"])
                if _text(pid):
                    pending.discard(_digest(key, _paper(pid)))
        if revised is not None:
            errors.extend(f"{issue}: {error}" for error in _citation_errors(note, revised))
        errors.extend(f"{issue}: {error}" for error in _search_errors(
            note, notes, revised, tracked, multiple=len(expected) > 1))
        errors.extend(f"{issue} ({note['question']}): {error}"
                      for error in _action_errors(note, original, notes, scoped or issue in expected))
    errors.extend(f"{issue}: unaddressed external evidence question" for issue in sorted(expected - seen))
    if queries:
        errors.append(f"{len(queries)} missing query issue(s). Review each --issue under the same issue_id, "
                      "including searches with no match or an access limit.")
    if pending:
        errors.append(f"{len(pending)} returned paper(s) missing. Match each query's paper_ids to "
                      "sources[].paper_id or reference, including inaccessible papers.")
    if not errors and revised is not None:
        hits = {_paper(pid) for note in checks for pid in (note.get("search") or {}).get("hits") or []}
        if hits or registered:
            report["retrieval_scope"] = {"pp_registered": registered, "declared_hits": len(hits),
                                         "host_coverage": "not_observed"}
        errors.extend(_change_errors(checks, original, revised, notes, report))
    if key and revised is not None:
        errors.extend(_host_check(key, host_sources, notes, report, host_questions))
    return errors


def _register_lookup(root, key, issue, data):
    """For separate network identities, only the original local process accesses the scope DB."""
    from literature_query import lookup_ids
    if (not isinstance(data, dict) or data.get("origin") != "external_lookup"
            or data.get("source") not in ("Crossref", "OpenAlex", "arXiv", "PubMed", "Europe PMC")
            or data.get("reading_status") != "not_checked" or not _text(issue)):
        raise ValueError("Expected a PP lookup result and a local issue ID")
    status, rows = data.get("status"), data.get("records")
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or data.get("returned", len(rows)) != len(rows)
            or bool(rows) != (status in ("candidates", "matched", "partial"))
            or status not in ("candidates", "matched", "partial", "passages", "not_found", "seed_not_found",
                              "no_passage", "fulltext_unavailable", "rate_limited", "error", "access_denied")):
        raise ValueError("Incomplete or inconsistent lookup response")
    ids = lookup_ids(data)
    passage_papers(root, passage_key=key, register=ids, issue=issue)
    receipt = dict(lookup_status=status, paper_ids=ids, issue_id=issue, reading_status="not_checked")
    if "missing_pmids" in data:
        receipt["missing_pmids"] = data["missing_pmids"]
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--record", help="Existing JSON note path, or - for stdin")
    action.add_argument("--bind-passage", action="store_true", help="Bind UTF-8 stdin locally for a separate lookup")
    action.add_argument("--register-lookup", metavar="KEY", help="Register a PP public lookup JSON on local stdin")
    parser.add_argument("--issue", help="Local issue ID for --register-lookup")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        if args.bind_passage or args.register_lookup is not None:
            if hasattr(sys.stdin, "reconfigure"):
                sys.stdin.reconfigure(encoding="utf-8-sig")
            if args.bind_passage:
                result = {"passage_key": bind_passage(args.project_root, sys.stdin.read())}
            else:
                result = _register_lookup(args.project_root, args.register_lookup, args.issue, json.load(sys.stdin))
            print(json.dumps(result))
            return 0
        content = sys.stdin.read() if args.record == "-" else Path(args.record).read_text(encoding="utf-8-sig")
        result = validate_record(json.loads(content))
    except (OSError, UnicodeError, ValueError, sqlite3.Error) as exc:
        print(f"evidence note error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["record_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
