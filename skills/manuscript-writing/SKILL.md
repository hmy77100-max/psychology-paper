---
name: manuscript-writing
description: 修改心理学论文段落、引言与讨论，包括直接贴在聊天里的原文。Revise or draft psychology manuscript paragraphs, including pasted text in Chinese or English. Check claims and citations when revising arguments. Use evidence-audit for read-only review.
---

# Manuscript Writing

For a standalone passage pasted in chat, use the author's exact text as `source_text` when checking the candidate. No attachment or target journal is needed for a local edit. In an existing project, use its manuscript and unit. Stage 1A produces candidates for author review and never edits manuscript files.

## Deterministic resource loading

On first use, run the [resource loader](../../scripts/load_skill_resources.py) with `--skill manuscript-writing`. Use one `--select` per key. Pick one task, language and section matching the passage. For a revision candidate, include its format and checker instructions in that same load. For example, a local Chinese abstract edit takes `--select axes.task.local-edit --select axes.language.chinese --select axes.section.abstract --select shared_loads.candidate_format`. The loader includes the shared core; direct entry needs no router visit.

For a review article synthesizing prior studies (综述正文), select `axes.section.review-body`. Use introduction for motivating the author's study and discussion for interpreting their results. Prioritize target journal requirements and learned writing conventions in `observed_style`. Treat examples in `journal_guidance` as guidance where the journal leaves a choice. Keep one working directory for evidence and delivery even when only a journal profile exists.

Use the candidate's `--project-root` (default current directory). Start even a request to “写顺一点” or “润色” as an ordinary edit. Pass the author's instruction via `--author-request`. Local, section and full revisions include `conditional_loads.literature_support`. Examine the step from the existing finding to the author's next question. Follow the evidence guidance where a link is missing. Keep explicit typo or punctuation fixes local with an `internal` excerpt. No external search for a mechanical correction.

Only for faithful `axes.task.translation` or agreed `axes.task.confirmed-polish`, pass the exact instruction via `--language-only-request` and use the returned `language_entry`. For polish also supply `--confirmed-batch` (latest saved TXT) and `--content-confirmation` (author's words) throughout the load. Keep the same `batch_path`, `expected_sha256` and `content_confirmation` in the update. If the claim or supporting evidence changes, return to ordinary editing. Reuse fully read resources in the same context. For an approved Chinese update to existing English, read the English original and select `--select axes.language.english --select conditional_loads.bilingual_sync`. After context loss or a version change, reload via manifest selectors.

Staging is optional. For staged reads, use `--plan --context-id <fresh-read-context>` with the needed selectors; metadata is not a completed read. Read each `--stage <id>` fully, then record its receipt_template with `read_complete: true` and the actual `output_ref`. Pass the explicit JSON list through `--receipts <path>` and check `--check-coverage` before dependent delivery.

For staged loads, keep the planned selectors for each stage and reuse valid receipts across modules in the same read context. Only attest a complete read. A receipt records delivery, not scientific verification.

On `LITERATURE_SUPPORT_REQUIRED`, keep the same task and batch. Use the returned literature guidance to check the claim. Show the author what the study actually tested, where you found it and how that changes your suggested wording. If verification falls short, say what you could check and offer a defensible revision. Retry with `evidence_review`.

For command errors, stop and correct the exact ARGUMENT_ERROR/RESOLUTION_ERROR defect without guessing selectors. For READ_RECEIPT_INVALID, inspect the stale/missing record and complete the required reads or replan.

Load a confirmed journal profile or `conditional_loads.confirmed_style_delta` only when an approved profile or style file applies to the requested section.

Select `shared_loads.theory_reasoning` when the current argument needs a theoretical bridge, competing predictions or interpretation of a mismatch; add `shared_loads.theory_examples` only when a worked example helps. Infer need from the author's task, not keywords. These are optional aids, not a sequence or a new review workflow; reuse already read resources.

Use `conditional_loads.prose_diagnostics` when the author requests less formulaic writing, supplies a voice sample, or a concrete prose problem remains after ordinary revision. It supplements, not replaces, the logical-unit and candidate contracts. Plan its load separately from literature, bilingual and revision-check preparation; reuse unchanged instructions.

Use `conditional_loads.revision_checks` for whole-manuscript preflight, budgets and decisions. A local candidate gets the record example and exact command from `shared_loads.candidate_format`. Look up unfamiliar keys with `--list-selectors`; use `--describe` for costs.

## Workflow

1. At revision scope selection, resolve unknown style preferences once per manuscript. Ask whether the author wishes to retain their original writing style. For a local edit, include the question with the first comparison and do not delay a local candidate. Reuse the answer across batches. Do not infer stylistic preferences from the draft alone. Read the passage in context. For an argument, start from the research question or claim the author wants to reach. Even if every citation is accurate, why would that next step follow?
2. Preserve approved statistics, citations, terminology, and evidence boundaries.
3. For full-manuscript work, run `revision_check.py preflight` against the actual standard project state, approved journal profile, source version and adopted counted baseline. Confirm the author's contribution direction before the outline. `workflow_guards.py body-budget` is arithmetic only, not full-mode permission. Never invent a journal-independent limit.
4. If the step needs evidence beyond checking existing citations, investigate that link separately before drafting. Use available search access and put the reasoning in the revised passage. Check affected claims. Preserve author decisions and seek targeted evidence-audit help for unresolved conflicts.
5. Prepare the next requested unit in the shared three-part TXT format. Follow the preflight handoff when working in a project.
6. Verify meaning, numbers, terms, source version, and projected body length where applicable.
   Match every applicable effective author requirement to the candidate location and verification result; distinguish checked, pending and out-of-scope dependencies. A discussion or structural checker pass alone is not semantic verification. Keep Chinese/English and cross-section dependencies pending until their actual artifacts have been checked.
7. For files or chat passages, run `revision_check.py candidate --save` before delivery. It uses `candidate_ids.py` to save the checked text as one editable TXT per batch. Use the returned file and receipt. A check alone returns `CHECKED_ONLY`.
8. After the author confirms the content, offer once, e.g. “这版内容就定下来了。还想让我只顺一下语言吗？” A saved file or “next” does not confirm content. Polish only on assent, using the latest wording in that batch's TXT. Respect a decline or a request to proceed or merge without interrupting. On a final manuscript request, merge the requested ranges with `revision_check.py decision`. Preserve explicitly retained text and route approved reusable preferences to style-delta.

For Word, use PP's `write_merged_docx` writer through the existing merge. Avoid generating the deliverable with a general-purpose Word tool or custom script. Follow the layout already agreed with the author or recorded in the journal profile's official submission requirements. If the source already meets it, just export. If no layout was specified, use APA manuscript formatting. The writer retains source styles. Apply any needed layout changes to the exported copy in place using its formatting controls, preserving wording, figures, tables and citation fields. If a style change cannot be applied, identify what remains when delivering the copy.

Do not invent facts, data, statistical results, citations, methods, or author decisions. Verified additions follow the existing task authorization. A user-approved candidate may be recorded in project state, but manuscript mutation is deferred to Stage 1B.


After understanding the design, use analysis-adapter to assess worthwhile questions about unused observations, including in general revision requests. Keep isolated language edits local. Computation follows existing authorization; proposed statistical changes do not authorize manuscript edits.
