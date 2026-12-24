# Candidate output format

From the first candidate, show the author all three plain TXT headings in this order, each with its content:

```text
English edit: Original English → Revised English → Chinese Translation
Chinese edit: Original Chinese → Revised Chinese → Necessary Notes
Chinese-to-English: Chinese Source → Revised English → Chinese Back-translation
```

Use the literal Chinese headings `中文原文 → 修改后中文 → 必要说明` and, for Chinese-to-English, `中文原文 → 修改后英文 → 中文回译`. Preserve the complete original logical unit even for a point edit. Keep units reviewable and length within scope. Expansion needs approval. In the notes (after the third part for translations), explain what changed and why. For an argument, check which inference needs evidence. Reuse verified passages or use the literature tool to find and read the source. Tie the claim to a short quotation and its page or section. Identify any gap that remains.

Run `python -X utf8 scripts/revision_check.py candidate --save --project-root ROOT --record -` with UTF-8 JSON on stdin. Deliver the saved TXT after `CANDIDATE_SAVED`. `CHECKED_ONLY` creates no file. For standalone chat text send `source_text` (exact original), `display_text`, `evidence_issues` and `evidence_review`. Only translation or agreed polish of confirmed content without open issues can use `language_only_request` and the loader’s `language_entry` instead. For file input add the review to this record:

```json
{
  "mode": "chinese",
  "source": {"path": "paper.docx", "sha256": "source digest"},
  "extraction": {"path": "source.txt", "sha256": "text digest", "source_sha256": "source digest"},
  "unit": {"id": "a1", "section": "abstract", "function": "report the outcome", "closure": "count and interpretation belong together", "spans": [[0, 100]]},
  "display_text": "中文原文\n…\n修改后中文\n…\n必要说明\n…"
}
```

Use `chinese`, `english` or `chinese-to-english`. Spans are ordered nonoverlapping half-open offsets in verified LF-normalized text. Separate distinct ranges by a blank line in both sections. For an existing TXT use `artifact` (path, sha256) instead of `display_text`. Update the same TXT with sidebar edits and `expected_sha256` from the latest read. Start the next batch in its own TXT. For adoption even before project setup, use `decision --save` (revision_checks) with the current TXT. Only confirm the units recorded as APPROVE_CURRENT in CHOICE_RECORDED. See revision_checks for intake, batches and reviews. Resolve errors and verify meaning and figures.

For edits prompted by a reviewer's comment, identify the comment and its section, page or paragraph. Clarify ambiguous locations. Present one argument unit at a time. Show all three parts in full in chat by copying the returned `display_text` verbatim, including the rationale. Give the plain filename without a download link. For a proposed change to a reported result, construct name, or central argument, cite the evidence and its location, explain what to retain or replace and why, and leave the choice to the author. If evidence is missing, keep the choice open. Flag affected passages for later review. Acceptance applies to the current unit.

For other deliveries, give a short receipt linking the saved TXT. Keep any preview under 300 Chinese characters or similarly brief in English. On first delivery, say “你可以在侧边栏直接修改这份文件里的修改稿，合稿时会采用这里最后保存的文字。” Briefly say what comes next and suggest one natural reply, such as “第二段留我的说法” or “继续看后两段”. Accept the author's own words. Do not expose internal field names or risk codes.
