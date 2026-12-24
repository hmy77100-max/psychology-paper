"""Resolve selected resources and the groups required by each declared task."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
from contextlib import closing
from itertools import islice
from pathlib import Path
from typing import NamedTuple, Sequence


DEFAULT_MAX_CHARS = None
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
POLISH = "axes.task.confirmed-polish"
LANGUAGE_TASKS = {POLISH, "axes.task.translation"}


class ResourceResolutionError(RuntimeError):
    """A declared Skill resource cannot be resolved exactly."""


class ResourceBudgetError(RuntimeError):
    """Selected resources exceed the allowed context budget."""


class LoadedResource(NamedTuple):
    relative_path: str
    content: str


class LoadResult(NamedTuple):
    skill: str
    selectors: tuple[str, ...]
    resources: tuple[LoadedResource, ...]
    total_chars: int


def _manifest_value(manifest: object, selector: str) -> list[str]:
    value = manifest
    for part in selector.split("."):
        if not isinstance(value, dict) or part not in value:
            raise ResourceResolutionError(
                f"unknown resource selector: {selector}; valid selectors: "
                + ", ".join(_selectors(manifest))
            )
        value = value[part]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ResourceResolutionError(f"resource selector is not a path list: {selector}")
    return value


def _selectors(value: object, prefix: str = "") -> list[str]:
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return [prefix]
    if isinstance(value, dict):
        return [s for k, child in value.items()
                for s in _selectors(child, f"{prefix}.{k}" if prefix else k)]
    return []


def _task_resources(manifest: dict, selected: Sequence[str]) -> list[str]:
    """Include a task's existing conditional group in direct and staged reads."""
    rules = manifest.get("task_loads", {})
    if not isinstance(rules, dict):
        raise ResourceResolutionError("task_loads must map tasks to conditional groups")
    paths = []
    for task, group in rules.items():
        if not isinstance(group, str) or not group:
            raise ResourceResolutionError(f"invalid task_loads group for {task}")
        key = f"axes.task.{task}"
        _manifest_value(manifest, key)
        resources = _manifest_value(manifest, f"conditional_loads.{group}")
        if key in selected:
            paths.extend(resources)
    return paths


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _resolve_resources(
    *,
    skill: str,
    selectors: Sequence[str],
    max_chars: int | None = DEFAULT_MAX_CHARS,
    plugin_root: Path | None = None,
) -> tuple[LoadResult, str, list[str]]:
    if not SKILL_NAME.fullmatch(skill):
        raise ResourceResolutionError(f"invalid skill name: {skill}")
    if max_chars is not None and max_chars < 1:
        raise ResourceBudgetError(f"character budget must be positive: {max_chars}")

    root = (plugin_root or PLUGIN_ROOT).resolve()
    skill_root = root / "skills" / skill
    manifest_path = skill_root / "manifest.yaml"
    if not manifest_path.is_file():
        raise ResourceResolutionError(f"skill manifest is missing: {manifest_path}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResourceResolutionError(f"skill manifest is invalid: {manifest_path}: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("skill") != skill:
        raise ResourceResolutionError(f"skill manifest identity mismatch: {manifest_path}")

    selected = ("always_load", *selectors)
    declared_paths = list(_manifest_value(manifest, "always_load"))
    declared_paths.extend(_task_resources(manifest, selected))
    for selector in selected[1:]:
        declared_paths.extend(_manifest_value(manifest, selector))

    resources: list[LoadedResource] = []
    seen: set[Path] = set()
    total_chars = 0
    for raw_path in dict.fromkeys(declared_paths):
        resolved = (skill_root / raw_path).resolve()
        if not _within(resolved, root):
            raise ResourceResolutionError(
                f"declared resource escapes plugin root: {raw_path}"
            )
        if not resolved.is_file():
            display_path = raw_path.removeprefix("./")
            raise ResourceResolutionError(
                f"declared resource is missing: {display_path}"
            )
        if resolved in seen:
            continue
        seen.add(resolved)
        content = resolved.read_text(encoding="utf-8")
        total_chars += len(content)
        resources.append(
            LoadedResource(
                relative_path=raw_path.removeprefix("./"),
                content=content,
            )
        )

    return LoadResult(
        skill=skill,
        selectors=tuple(selected),
        resources=tuple(resources),
        total_chars=total_chars,
    ), hashlib.sha256(manifest_path.read_bytes()).hexdigest(), _selectors(manifest)


def describe_resources(**kwargs) -> dict:
    """Plan exact loads, including complete costs, without printing instruction text."""
    result, manifest_hash, selectors = _resolve_resources(**kwargs)
    budget = kwargs.get("max_chars", DEFAULT_MAX_CHARS)
    cumulative = 0
    first_overflow = None
    records = []
    for resource in result.resources:
        cumulative += len(resource.content)
        if budget is not None and cumulative > budget and first_overflow is None:
            first_overflow = resource.relative_path
        records.append({"path": resource.relative_path, "chars": len(resource.content),
                        "sha256": hashlib.sha256(resource.content.encode("utf-8")).hexdigest()})
    return {"skill": result.skill, "selectors": result.selectors, "valid_selectors": selectors,
            "manifest_sha256": manifest_hash, "resources": records,
            "total_chars": result.total_chars, "budget": budget, "first_overflow": first_overflow}


def load_skill_resources(**kwargs) -> LoadResult:
    result, _, _ = _resolve_resources(**kwargs)
    budget = kwargs.get("max_chars", DEFAULT_MAX_CHARS)
    if budget is not None and result.total_chars > budget:
        cumulative = 0
        first = ""
        for resource in result.resources:
            cumulative += len(resource.content)
            if cumulative > budget:
                first = resource.relative_path
                break
        raise ResourceBudgetError(
            f"resource content requires {result.total_chars} characters; budget is {budget}; "
            f"first overflow: {first}; use --describe for the complete plan"
        )
    return result


def render_text(result: LoadResult) -> str:
    sections = [
        f"--- resource: {resource.relative_path} ---\n{resource.content.rstrip()}"
        for resource in result.resources
    ]
    return "\n\n".join(sections) + "\n"


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def _request_key(text):
    if not text or not text.strip():
        return ""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return _digest(" ".join(normalized.split()))


def _scope_store(root) -> tuple[str, Path]:
    """Identify the session and workspace without opening or creating the store."""
    session = (os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")
               or os.getenv("CLAUDE_CODE_SESSION_ID") or "")
    context = _digest(session, os.path.normcase(str(Path(root).resolve())))
    owner = _digest(str(Path.home()))[:16]
    folder = Path(tempfile.gettempdir()) / ("psychology-paper-" + owner)
    return context, folder / "scope.sqlite3"


def _ordinary_scope(root, request, *, register=False, previous=None, check_first=False):
    """Share ordinary scope between CLI processes. Candidate checks only read it."""
    context, path = _scope_store(root)
    folder = path.parent
    key, prior = _request_key(request), _request_key(previous)
    now = int(time.time())
    if register:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or path.is_symlink():
        raise OSError("Unexpected temporary scope path")
    if not register and not path.exists():
        return False
    mode = "rwc" if register else "rw" if prior else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        if register:
            db.execute("CREATE TABLE IF NOT EXISTS ordinary_scope (context TEXT, request TEXT, "
                       "expires INTEGER, PRIMARY KEY(context,request)) WITHOUT ROWID")
            db.execute("DELETE FROM ordinary_scope WHERE expires<=?", (now,))
            # Check the exact request under the same write lock as registration.
            # An unlabelled scope still guards narrowing but never listed PDFs.
            first = not check_first or db.execute(
                "SELECT 1 FROM ordinary_scope WHERE context=? AND request=?", (context, key)
            ).fetchone() is None
            db.execute("INSERT OR REPLACE INTO ordinary_scope VALUES (?,?,?)", (context, key, now + 86400))
            return first
        if prior and prior != key:
            # Older invocations omitted the initial request. Associate it only when
            # the caller supplies both the earlier and a different later message.
            db.execute("UPDATE OR REPLACE ordinary_scope SET request=? "
                       "WHERE context=? AND request='' AND expires>?", (prior, context, now))
        return db.execute("SELECT 1 FROM ordinary_scope WHERE context=? AND request IN ('',?) "
                          "AND expires>? LIMIT 1", (context, key, now)).fetchone() is not None


def language_entry(skill, selectors, request, project_root, *, confirmation=None, batch=None):
    """Carry a narrow task choice across CLI calls, without storing the author's text."""
    tasks = {key for key in selectors if key.startswith("axes.task.")}
    if (skill != "manuscript-writing" or len(tasks) != 1 or
            "conditional_loads.literature_support" in selectors or
            not isinstance(request, str) or not request.strip() or project_root is None):
        return None
    task = tasks.pop()
    if task not in LANGUAGE_TASKS:
        return None
    workspace = Path(project_root).resolve()
    fields = ["pp-language-v1", os.path.normcase(str(workspace)), task, request.strip()]
    if task == POLISH:
        if not isinstance(confirmation, str) or not confirmation.strip() or not batch:
            return None
        from revision_check import confirmed_batch_version
        try:
            version = confirmed_batch_version(workspace, batch)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        fields.extend([confirmation.strip(), *version])
    data = json.dumps(fields, ensure_ascii=False)
    return task.split(".")[-1] + ":" + hashlib.sha256(data.encode("utf-8")).hexdigest()[:24]


def matches_language_entry(record, project_root):
    # A consistency check, not authentication of the request or of the caller.
    entry, request = record.get("language_entry"), record["language_only_request"]
    if not isinstance(entry, str):
        return False
    selector = "axes.task." + entry.partition(":")[0]
    if selector == POLISH:
        return entry == language_entry("manuscript-writing", [selector], request, project_root,
                                       confirmation=record.get("content_confirmation"), batch=record.get("batch_path"))
    if record.get("mode") != "chinese-to-english":
        return False
    if entry != language_entry("manuscript-writing", [selector], request, project_root):
        return False
    try:
        return not _ordinary_scope(project_root, request)
    except (OSError, sqlite3.Error):
        return False


def project_pdf_names(project_root) -> list[str]:
    """Offer a small sample of filenames only, independent of Skill resolution."""
    try:
        root = Path(project_root).absolute()
        if any(part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction())
               for part in (*reversed(root.parents), root)):
            return []
        root = root.resolve()
        if root == root.parent or _within(Path.home().resolve(), root) or _within(root, PLUGIN_ROOT):
            return []
        names = []
        with os.scandir(root) as entries:
            for entry in islice(entries, 128):
                if (entry.name.casefold().endswith(".pdf") and entry.name.isprintable()
                        and entry.is_file(follow_symlinks=False)):
                    names.append(entry.name)
                    if len(names) == 8:
                        break
        return sorted(names, key=str.casefold)
    except OSError:
        return []


def _delivery_scope(args, *, complete=True):
    """Only real CLI resource deliveries set scope. Metadata and library reads stay pure."""
    if args.skill != "manuscript-writing":
        return {}
    tasks = {s for s in args.select if s.startswith("axes.task.")}
    if tasks - LANGUAGE_TASKS or (tasks and "conditional_loads.literature_support" in args.select):
        preview = complete and not args.check_coverage and bool((args.author_request or "").strip())
        first = _ordinary_scope(args.project_root, args.author_request or args.language_only_request,
                                register=True, check_first=preview)
        scope = {}
        if preview and first:
            names = project_pdf_names(args.project_root)
            if names:
                scope["project_pdf_names"] = names
        if complete:
            from project_state import journal_guidance, pending_journal
            sections = {s.removeprefix("axes.section.") for s in args.select if s.startswith("axes.section.")}
            scope.update(journal_guidance(args.project_root, sections.pop() if len(sections) == 1 else None))
            scope.update(pending_journal(args.project_root))
        return scope
    elif complete and POLISH in tasks:
        return {"language_entry": args.polish_entry} if getattr(args, "polish_entry", None) else {}
    elif complete:
        entry = language_entry(args.skill, args.select, args.language_only_request, args.project_root)
        if entry:
            if _ordinary_scope(args.project_root, args.language_only_request, previous=args.author_request):
                return {"status": "LITERATURE_SUPPORT_REQUIRED",
                        "errors": ["Ordinary revision already loaded. Use its literature support and submit "
                                   "evidence_review. Only a later, different author instruction can narrow scope."]}
            return {"language_entry": entry}
    return {}


class ResourceArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(f"ARGUMENT_ERROR: {message}")


def build_parser() -> argparse.ArgumentParser:
    parser = ResourceArgumentParser(
        description="Load only Manifest-selected resources for one psychology-paper Skill."
    )
    parser.add_argument("--skill", required=True)
    parser.add_argument("--select", action="append", default=[])
    parser.add_argument("--author-request", help="Original ordinary revision instruction, before any later narrowing")
    parser.add_argument("--language-only-request", help="Author's assent to polish confirmed content or request to translate")
    parser.add_argument("--content-confirmation", help="Author's actual confirmation of this batch's content")
    parser.add_argument("--confirmed-batch", help="Existing editable batch TXT relative to the project root")
    parser.add_argument("--project-root", type=Path, default=Path("."), help="Candidate workspace for writing requests")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS,
                        help="Optional instruction-body character limit per load or requested stage")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--describe", action="store_true")
    modes.add_argument("--list-selectors", action="store_true")
    modes.add_argument("--plan", action="store_true", help="Plan whole-resource stages without loading bodies")
    modes.add_argument("--stage", type=int, help="Read a planned stage after acknowledged predecessors")
    modes.add_argument("--check-coverage", action="store_true", help="Check caller-attested reading coverage")
    parser.add_argument("--context-id", help="Fresh task/read-context ID; change after context loss")
    parser.add_argument("--receipts", type=Path, help="Task-local JSON list of explicit read attestations")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.skill == "manuscript-writing":
        # Old callers still get an ordinary edit, including the full literature group.
        if POLISH in args.select:
            args.polish_entry = language_entry(args.skill, args.select, args.language_only_request,
                args.project_root, confirmation=args.content_confirmation, batch=args.confirmed_batch)
        args.select = ["axes.task.local-edit" if s == "axes.task.wording-only" or
                       (s == POLISH and not args.polish_entry) else s for s in args.select]
    staged = args.plan or args.stage is not None or args.check_coverage
    if staged and not args.context_id:
        parser.error("staged reads require --context-id")
    if not staged and (args.context_id or args.receipts):
        parser.error("--context-id/--receipts require a staged mode")
    if args.plan and args.receipts:
        parser.error("--plan does not consume or acknowledge receipts")
    from resource_stages import ReceiptError, build_plan, load_stage, check_coverage
    from resource_stages import loader as staged_loader
    try:
        if staged:
            request = dict(skill=args.skill, selectors=args.select, context_id=args.context_id,
                           max_chars=args.max_chars)
            if args.plan:
                payload = build_plan(**request)
            else:
                receipts = []
                if args.receipts:
                    try:
                        receipts = json.loads(args.receipts.read_text(encoding="utf-8-sig"))
                    except (OSError, ValueError) as exc:
                        raise ReceiptError("receipt file is unreadable or invalid JSON") from exc
                if args.check_coverage:
                    payload = check_coverage(**request, receipts=receipts)
                    if payload["status"] == "ACKNOWLEDGED":
                        payload.update(_delivery_scope(args))
                else:
                    payload = load_stage(**request, stage_id=args.stage, receipts=receipts)
                    if payload["status"] == "DELIVERED_NOT_ACKNOWLEDGED":
                        _delivery_scope(args, complete=False)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 1 if payload.get("status") in ("INCOMPLETE", "LITERATURE_SUPPORT_REQUIRED") else 0
        if args.describe or args.list_selectors:
            plan = describe_resources(skill=args.skill, selectors=args.select, max_chars=args.max_chars)
            print(json.dumps(plan["valid_selectors"] if args.list_selectors else plan, ensure_ascii=False, indent=2))
            return 0
        result = load_skill_resources(
            skill=args.skill,
            selectors=args.select,
            max_chars=args.max_chars,
        )
        scope = _delivery_scope(args)
    except (OSError, sqlite3.Error) as exc:
        print(f"resource loader error: SCOPE_UNAVAILABLE: {exc}", file=sys.stderr)
        return 2
    except ReceiptError as exc:
        print(f"resource loader error: READ_RECEIPT_INVALID: {exc}", file=sys.stderr)
        return 2
    except (ResourceResolutionError, ResourceBudgetError,
            staged_loader.ResourceResolutionError, staged_loader.ResourceBudgetError) as exc:
        kind = "BUDGET_EXCEEDED" if isinstance(
            exc, (ResourceBudgetError, staged_loader.ResourceBudgetError)
        ) else "RESOLUTION_ERROR"
        print(f"resource loader error: {kind}: {exc}", file=sys.stderr)
        return 2
    if scope.get("status") == "LITERATURE_SUPPORT_REQUIRED":
        print(json.dumps(scope))
        return 1
    sys.stdout.write(render_text(result))
    if scope:
        print(json.dumps(scope, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
