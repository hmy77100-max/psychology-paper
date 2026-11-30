---
name: manuscript-writing
description: Draft or revise Chinese and English psychology manuscript sections as evidence-bounded, journal-aware, TXT-ready candidates; Stage 1A never writes source documents.
---

# Manuscript Writing

Use this skill after the task scope, authoritative source, and evidence ceiling are known. It produces candidates for user review; Stage 1A never edits manuscript files.

## Deterministic resource loading

On first use, run the [resource loader](../../scripts/load_skill_resources.py) with `--skill manuscript-writing`. Use one `--select` per key. Pick one task, language and section matching the passage. For a revision candidate, include its format and checker instructions in that same load. For example, a local Chinese abstract edit takes `--select axes.task.local-edit --select axes.language.chinese --select axes.section.abstract --select shared_loads.candidate_format`. The loader includes the shared core; direct entry needs no router visit.

On a follow-up in the same context, reuse this entry and unchanged resources already read in full. When the author accepts the Chinese wording and asks to update existing English, read the English original and use `--select axes.language.english --select conditional_loads.bilingual_sync` for the new guidance. Normal loads still include the core. After context loss or a version change, read the needed resources again. Resolve them through manifest selectors rather than browsing the plugin tree.

Staging is optional. For staged reads, use `--plan --context-id <fresh-read-context>` with the needed selectors; metadata is not a completed read. Read each `--stage <id>` fully, then record its receipt_template with `read_complete: true` and the actual `output_ref`. Pass the explicit JSON list through `--receipts <path>` and check `--check-coverage` before dependent delivery.

For staged loads, keep the planned selectors for each stage and reuse valid receipts across modules in the same read context. Only attest a complete read. A receipt records delivery, not scientific verification.

Stop a failed invocation. Correct exact ARGUMENT_ERROR/RESOLUTION_ERROR defects; do not guess selectors. For READ_RECEIPT_INVALID, inspect the stale/missing record and complete the required reads or replan.

Load a confirmed journal profile or `conditional_loads.confirmed_style_delta` only when an approved profile or style file applies to the requested section.

Select `shared_loads.theory_reasoning` when the current argument needs a theoretical bridge, competing predictions or interpretation of a mismatch; add `shared_loads.theory_examples` only when a worked example helps. Infer need from the author's task, not keywords. These are optional aids, not a sequence or a new review workflow; reuse already read resources.

Use `conditional_loads.prose_diagnostics` when the author requests less formulaic writing, supplies a voice sample, or a concrete prose problem remains after ordinary revision. It supplements, not replaces, the logical-unit and candidate contracts. Plan its load separately from literature, bilingual and revision-check preparation; reuse unchanged instructions.

Use `conditional_loads.literature_support` for citation-dependent argument work, `conditional_loads.bilingual_sync` for authorized paired updates, and `conditional_loads.revision_checks` for whole-manuscript preflight, budgets and decisions. A local candidate gets the record example and exact command from `shared_loads.candidate_format`. Look up unfamiliar keys with `--list-selectors`; use `--describe` for costs.

## Workflow

1. Read the exact source passage and enough context to determine its function.
2. Preserve approved statistics, citations, terminology, and evidence boundaries.
3. For full-manuscript work, run `revision_check.py preflight` against the actual standard project state, approved journal profile, source version and adopted counted baseline. Confirm the author's contribution direction before the outline. `workflow_guards.py body-budget` is arithmetic only, not full-mode permission. Never invent a journal-independent limit.
4. Check actual changes in meaning and dependent locations. Use existing verified evidence and authorization to proceed; seek targeted evidence-audit support for material unresolved conflicts, not every scientific wording edit. Do not silently strengthen or weaken claims.
5. After reading the project, follow the preflight handoff to the next requested TXT candidate. Present the three parts using the shared candidate format.
6. In a project the candidate command assigns the file for each new batch. For a standalone numbered TXT, use `candidate_ids.py` and reuse the number when revising that batch.
7. Verify meaning, numbers, terms, source version, and projected body length where applicable. In a project, deliver the TXT returned by `revision_check.py candidate --save`; the shared format covers in-place updates. Resolve validation errors before delivery.
   Match every applicable effective author requirement to the candidate location and verification result; distinguish checked, pending and out-of-scope dependencies. A discussion or structural checker pass alone is not semantic verification. Keep Chinese/English and cross-section dependencies pending until their actual artifacts have been checked.
8. Interpret the author's reply in context. “Next” advances to the next batch. Apply any requested edits in that batch's file. On a final manuscript request, merge the requested ranges with `revision_check.py decision`. Preserve explicitly retained text and route approved reusable preferences to style-delta.

For Word, use PP's `write_merged_docx` writer through the existing merge. Avoid generating the deliverable with a general-purpose Word tool or custom script. Follow the layout already agreed with the author or recorded in the journal profile's official submission requirements. If the source already meets it, just export. If no layout was specified, use APA manuscript formatting. The writer retains source styles. Apply any needed layout changes to the exported copy in place using its formatting controls, preserving wording, figures, tables and citation fields. If a style change cannot be applied, identify what remains when delivering the copy.

Do not invent facts, data, statistical results, citations, methods, or author decisions. Verified additions follow the existing task authorization. A user-approved candidate may be recorded in project state, but manuscript mutation is deferred to Stage 1B.


After understanding the design, use analysis-adapter to assess worthwhile questions about unused observations, including in general revision requests. Keep isolated language edits local. Computation follows existing authorization; proposed statistical changes do not authorize manuscript edits.
