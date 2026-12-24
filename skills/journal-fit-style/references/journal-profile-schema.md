# Journal profile schema

For a profile to review, submit JSON once to `python -X utf8 scripts/revision_check.py journal --save --project-root ROOT --record -`. Use the manuscript workspace throughout. For a chat-only discussion without file permission, stay in chat.

- `journal_name`, `verified_on`, `official_requirements` with official URL and date. Include `manuscript_fit`, `revision_implications` and `largest_submission_risk` as known.
- `display_text`: author's complete review text including policy sources and manuscript fit. Leave observations below to the renderer.
- `observed_style`: list each `dimension`, `source` (DOI or URL and passage location), `observation` (how the paper handles it, including differences), `implication` (suggestion for this manuscript). Use strings. Add `sections` with applicable writing section keys such as ["review-body"] or ["introduction","discussion"]. Omit for general observations. Preserve specifics and tables. Use [] if no example was verified.

Show the returned `display_text` or the review file unchanged. Only on the author's approval of that preview repeat the command with `--intent APPROVE_CURRENT --author-response "actual reply"` and only `{"sha256":"preview receipt value"}` on stdin. PP publishes the same text to `.psychology-paper/JOURNAL_PROFILE.md` and links existing projects. For changes, refresh the draft with `expected_sha256` of the current draft and preserve untouched content. Never create a partial PROJECT.md or switch directories.

For whole-manuscript preflight, use JSON frontmatter with these fields plus `body_budget`: `limit`, `unit` (words or characters), `counting_scope`, `source_url` and `verified_on`. These must reflect a verified journal rule and a compatible counting convention, not a global default. Keep missing or incompatible rules unresolved; do not mark the profile approved merely to pass the checker. The adopted project baseline is separate from this journal policy record.

Official requirements and observed style must remain in separate sections. Article examples support observations; they do not become formal policy.
