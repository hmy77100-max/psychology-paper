# Task-scoped bilingual synchronization

Offer paired English candidates when the author requests ongoing Chinese–English alignment. Record the standing scope (units, language direction, output destination) and keep it until changed; do not ask again for each in-scope update. This is task-level synchronization when new text is supplied or an authorized file is read, not a background file watcher or automatic TXT monitoring.

Run `scripts/revision_check.py sync --project-root ROOT --record RECORD.json` on the pair. The record supplies `authorized`, `unit_id`, `chinese` (path, sha256), `chinese_status` (CANDIDATE or APPROVED), `english` (path, sha256) if present, and `english_based_on_sha256`. Reuse a current pair. A changed Chinese version or missing English calls for a new English candidate; reconcile unreadable or changed files first. This checks versions only; check the translation against the text.

Compare argument order, construct names, qualifiers, sample descriptors, numbers, statistics and citations sentence by sentence. Translate the current Chinese text, not an older English draft's stronger claim. Preserve author changes and flag conflicting meanings rather than picking one silently. Update the terminology ledger only within its authorization.

If Chinese remains a candidate, English remains a candidate; approval of Chinese is not automatic approval of English. Provide the normal language-specific three-part candidate and brief alignment notes outside manuscript prose. No source-document overwrites, invented real-time service, automatic English adoption or repeated full-manuscript output. Broader filesystem monitoring requires a separate explicit implementation request.
