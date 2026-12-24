# Changelog

## 0.10.0 — 2026-12-24

- Carry the author's saved TXT edits into a wider revision. Preserve both files and ask which version to use when passages overlap only in part. Check the actual choice before reporting adoption.
- Retrieve local choices after reopening the workspace. On a separate merge request, resolve the approved text in the original project directory and export a new TXT or Word copy.
- Keep confirmed journal observations available for a later local edit or project. Use the same reviewed profile when the project is created between preview and confirmation.
- Improve citation recognition and the distinction between a synthesis, an individual finding and a proposed explanation. Check for missing sources before declaring evidence unavailable.
- Link selected statistics to a source passage and the original analysis artifact. Distinguish a method description from an actual dependency check.
- Complete the Claude Code marketplace description and show revision examples, usage and limits at the top of the README.

## 0.9.0 — 2026-12-19

- Compare original and revised citations. Flag removed sources for review and place suggested citations beside the claims they support. Authors decide which evidence to retain.
- Check the argument and its sources on ordinary revision requests. Offer optional language polishing after the author confirms the content. Explicit spelling, punctuation and translation requests keep their narrow scope.
- Write the checked candidate directly to the editable TXT. Link existing local batches to a full manuscript project so the author’s latest edits remain available for the final merge.
- Separate manuscript context from public literature queries. A managed host can pass search and open events to PP for a second check of omitted papers. Ordinary installations only check records supplied to PP.

## 0.8.0 — 2026-11-30

- Deliver each revision batch as one editable TXT file. Further edits to the same batch use the same file. At the author's request, the merge command reads the latest revised passages and writes them to a copy of the source Word document. Authors can keep the original wording elsewhere.
- Route reviewer comments to the specific passage under discussion. Show the original, revision and translation together, with the evidence and choices behind substantive changes.
- Reuse the recorded journal layout for Word delivery. Apply the APA manuscript-format fallback to the exported copy when the project has no agreed layout.
- Focus local and bilingual edits on the selected resources. The resource loader can return a complete selection above 12,000 characters in one call. Deduplication, character counts, optional staged reads and caller-selected limits remain available.

## 0.7.0 — 2026-11-22

- Search five public literature sources through one on-demand entry. Compare duplicate and related records while preserving their sources and versions.
- Save selected citations and PDFs across manuscript projects in a local personal library. Retrieve original highlights through read-only local Zotero access. The author chooses which material to keep or cite.
- Extend the existing analysis interface with optional R implementations for bounded ANOVA, regression, mixed models, mediation/moderation and CFA/SEM. Record the origin of an analysis, including exploratory choices and attempted specifications.
- Set the minimum recommended Codex configuration to GPT-5.6-Sol with medium reasoning effort. Prepare five handoff scenarios for future author-led assessment.

## 0.6.0 — 2026-11-16

- Connect study-design understanding to checks of retained observations and information used by the analysis, even for a general manuscript-revision request. Merge the cue into existing routing and analysis resources; remove conflicting explicit-request-only gates while preserving computation authorization. Keep method research conditional and adoption author-led, without a new backend or workflow. The author accepted two ordinary-request simulations on 2026-11-15 and seven additional boundary scenarios on 2026-11-16; these do not establish accuracy for every method or model.
- Share four analysis intents and one specification/result contract across the existing five Skills. Separate open method learning, authorized candidate calculation, formal specification and verification; calculation does not adopt results or authorize manuscript writes.
- Add a controlled Python runner for descriptive statistics, scale scoring, Welch/Student/paired t tests and Pearson correlation, with optional runtime dependencies, actual-input preflight, provenance and candidate artifacts.
- Expose compact per-method field contracts from the same field definitions used by validation; keep queries read-only and independent of optional statistics packages. Running an analysis already performs runtime checks, so a separate preflight is for diagnosis rather than a mandatory duplicate step.
- Bind registry adoption to explicit confirmation and actual run hashes; distinguish scientific-specification changes, numerical differences and same-engine reproduction in comparisons, with special relative tolerance for p values.
- Add a minimal Claude Code wrapper over the same Skill/resource/script tree. Both host manifests now declare 0.6.0. Release scope is basic loadability and shared helper interfaces; CC business-effect evaluation is deferred by the author, with no paid CC model call required.
- Record local regression, independent numerical references and 48 real-host first attempts in `docs/validation/global-statistics-cc.md`, including failures and separate targeted retests. Cross-host behavioral acceptance has not passed; static validation and successful calculations do not establish it.

## 0.5.2 — 2026-11-14

- Add a blue-teal and gold quill icon for the plugin listing and composer, bundled locally with no external image dependency.
- Add two separately optional shared resources for theoretical reasoning and worked examples within the three existing journal, review and writing modules; no fixed drafting sequence or new top-level workflow.
- Reuse existing source-verification guidance for literature support and contribution planning. Bind attributed claims to short original evidence and locators; distinguish actual instrument versions from their development and adaptation lineage.
- Retain affirmative abstract-supported recommendations with an explicit access label; missing full text leaves adoption and further checking to the author. Evidence notes do not replace substantive explanations or become manuscript boilerplate.
- Keep the resource loader, analysis programs and default resource bodies unchanged. Existing installations require an explicit update to 0.5.2.

## 0.5.1 — 2026-11-11

- Consolidate author-led writing guidance into one shared short core for routing, direct writing and review; remove fixed paragraph sequences, caveat-location quotas and automatic audit escalation for supported in-scope wording changes.
- Make revision-order dependencies advisory while retaining source/version, candidate integrity, approval and budget checks; later body or abstract changes still mark dependent units pending.
- Extend existing staged read receipts with validated origin requests, allowing identical resources to be reused across modules and selector changes in the same context. Preserve legacy plan-bound receipts, the 12,000-character budget, explicit read attestations and ordinary loading for small tasks.
- Keep manuscript and source-data writes unavailable. Local validation and cost measurements are recorded in `docs/validation/author-led-core.md`. Updating source alone does not refresh an existing plugin installation.

## 0.5.0 — 2026-10-07

- Add optional manifest-bound resource stage plans, canonical cross-stage deduplication and explicit same-context read attestations; keep the 12,000-character body budget and whole-resource groups.
- Separate argument, resolution, capacity and read-receipt failures; add regression coverage for the observed three-supplement overflow and complete staged CLI journeys. Read coverage is not comprehension or manuscript verification; see `docs/validation/resource-stages.md`.

- Add focused prose diagnostics, over-editing protections, evidence-aware contribution wording and author-sample observations within the existing candidate workflow.
- Add configurable, explicitly invoked collaboration perspectives without a default multi-agent panel; preserve evidence-based dissent and researcher decisions.
- Clarify item-level partial approval, rejection, intentional holds, supersession, save receipts and cumulative decision recovery in existing project records.
- Require task-scoped requirement-to-candidate verification, including relevant cross-section and bilingual dependencies; structural checks do not establish scientific correctness.
- Preserve source manuscripts and data. Installation is a separate explicit step; see `docs/validation/writing-collaboration.md` and `docs/validation/resource-stages.md` for pre-release verification scope and limits.

## 0.4.0 — 2026-09-30

- Enforce complete three-part candidate artifacts with actual source/extraction hashes and logical-unit spans; keep unrestricted author replies and candidate-only manuscript boundaries.
- Add read-only full-revision preflight, body/abstract/keywords stage checks, proposed approval transitions, current-baseline budget checks and dependent-section invalidation.
- Add exact keyword routing, focused literature support, author-led journal contribution planning and task-scoped bilingual freshness checks.
- Prioritize introduction evidence for the research-question/hypothesis chain; recommend citations for incremental argumentative value, not volume.
- Preserve and extend current-manuscript authority, deep-review coverage, competing explanations and prioritized repair advice.
- Add complete resource cost diagnostics, selector inventory, canonical deduplication and hash-based reuse guidance without raising the 12,000-character default budget.
- Add synthetic regression journeys and cross-platform CI. No private manuscript materials, background watchers, automatic translation approval, source-document writes or installation-cache updates.

Validation scope and outstanding live-agent acceptance are documented in `docs/validation/author-led-workflow.md`. Automated structural/state checks do not prove scientific quality, token savings or immunity to long-run execution drift.

## 0.3.0 — 2026-09-19

- Extend read-only review with targeted external evidence verification and explicit source/access boundaries.
- Add design-aware methods review, contribution/target-journal comparison, and resource-sensitive revision options.
- Add bounded quality review, duplicate/conflict reconciliation, and evidence-based issue closure/reopening.
- Reuse confirmed journal/article context and existing memory without repeated positioning or automatic state creation.
- Preserve the short review route and separate advice from editing/analysis execution.
- Add optional read-only evidence/issue record checkers; structural completeness does not establish scientific correctness.

Validated with 108 automated tests and documented synthetic scenarios. These checks do not establish improved acceptance rates or long-run scientific reliability.

## 0.2.0

Previous published plugin baseline.
