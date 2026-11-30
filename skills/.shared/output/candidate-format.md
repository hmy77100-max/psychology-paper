# Candidate output format

From the first candidate, show the author all three plain TXT headings in this order, each with its content:

```text
English edit: Original English → Revised English → Chinese Translation
Chinese edit: Original Chinese → Revised Chinese → Necessary Notes
Chinese-to-English: Chinese Source → Revised English → Chinese Back-translation
```

Use the literal Chinese headings `中文原文 → 修改后中文 → 必要说明` and, for Chinese-to-English, `中文原文 → 修改后英文 → 中文回译`. Preserve the complete original logical unit even for a point edit. Keep units reviewable and length within scope. Expansion needs approval. In the notes (after the third part for translations), explain what changed and why. For an argument, check which inference needs evidence. Reuse verified passages or use the literature tool to find and read the source. Tie the claim to a short quotation and its page or section. Identify any gap that remains. Wording-only edits stay local.

For each batch in a PP project, run `scripts/revision_check.py candidate --save --project-root ROOT --record RECORD.json`. Minimal UTF-8 record (use the actual values):

```json
{
  "mode": "chinese",
  "source": {"path": "paper.docx", "sha256": "source digest"},
  "extraction": {"path": "source.txt", "sha256": "text digest", "source_sha256": "source digest"},
  "unit": {"id": "a1", "section": "abstract", "function": "report the outcome", "closure": "count and interpretation belong together", "spans": [[0, 100]]},
  "batch_path": "10000-Introduction-p1-p2.txt",
  "display_text": "中文原文\n…\n修改后中文\n…\n必要说明\n…"
}
```

Use `chinese`, `english` or `chinese-to-english`. Verify the extraction once. Spans are ordered nonoverlapping half-open offsets in LF-normalized text; multiple spans join with two newlines. For an existing candidate TXT, supply its `artifact` path and sha256 instead of `display_text`. To revise the same batch, read the same TXT including sidebar edits and send the updated text with `expected_sha256` from that read. A stale read calls for reopening the file. Start the next batch in its own TXT. Resolve errors before delivery and check meaning and figures.

For edits prompted by a reviewer's comment, locate the cited passage in the manuscript under review. Identify the comment and the section, page or paragraph. Clarify the location if ambiguous. Present one argument unit at a time. Save its editable TXT and show all three parts in full in chat. Include the same rationale in both places (in 必要说明 for a Chinese edit, after the translation otherwise). Give the plain filename without a download link. For a proposed change to a reported result, construct name, or central argument, cite the evidence and its location, explain what to retain or replace and why, and leave the choice to the author. If evidence is missing, keep the choice open. Flag affected passages for later review. Acceptance applies to the current unit.

For other candidate deliveries, link the TXT and keep any preview under 300 Chinese characters or similarly brief in English. On first delivery, say “你可以在侧边栏直接修改这份文件里的修改稿，合稿时会采用这里最后保存的文字。” At each handoff, briefly say what comes next and give one natural reply that fits the passage, such as “第二段留我的说法” or “继续看后两段”. Accept the author's own words. Do not expose internal field names or risk codes.
