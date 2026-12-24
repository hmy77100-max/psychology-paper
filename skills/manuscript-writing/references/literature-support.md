# Literature support for the author's question

Follow the author's argument. Connect the research question to hypotheses with supporting evidence, without a fixed order or citation quota.

Check definitions against original texts, measures against the version used, and findings against methods and results. Intentions can motivate behavioral predictions without establishing behavior change. Stop when the question is answered.

Use existing search authorization for gaps even on ordinary edits. Search concepts beyond cited names and years. Seek direct tests of a proposed process, then missing links separately. Check constructs, samples, measures, results and counterexamples. When the task or comparison changes, check what justifies the new prediction separately. Distinguish prior findings from the author's inference.

Check supplied sources first. For a public claim still needing evidence, search online when authorized and available, even without a PDF, full reference or personal library. Use public clues such as author, year, concepts, methods and findings. Check the reported comparison and direction against the results. In the candidate directory bind the exact original passage on local stdin to `python -X utf8 scripts/review_evidence.py --bind-passage`. In a separate call run `python -X utf8 scripts/literature_query.py --passage-key KEY --issue ID --brief --query "public terms"`. If network and local users differ, query without either local flag, then pass its unchanged JSON locally to `review_evidence.py --register-lookup KEY --issue ID`. Keep the key and manuscript local. Open every distinct paper/version returned, including contrary or peripheral findings. Read the relevant passage or author abstract. Report access failures.

Cite findings, theories and methods beside the claim. Respect author restrictions, retain adequate citations, distinguish original theories from later accounts and leave unused leads in notes.

Organize evidence by claim, not by paper. Assess agreement separately for each finding. Map what each study contributes to the author's claim.

Always use parenthetical citations (后引) for:

- Concept definitions, meanings, defining features, dimensions and core theoretical propositions.
- Sources published before 2010.
- Synthesized claims.
- Studies sharing a broad research design and reporting convergent findings for the same relationship or outcome.

State the supported phenomenon, relationship or theoretical proposition directly. Group sources after each shared claim (A, 2012; B, 2016) in clause order, else oldest first. Preserve relevant conditions, differences and disagreements within the synthesis.

Only when none of the above parenthetical citation conditions apply, make researchers the subject (前引) for key studies or exceptions.

Revisit a cited study only when it advances the argument. On ties, favor newer work. No quotas.

Put the author-facing recommendation in both `conclusion` and notes. Explain reasons, incremental value and how differences in design or outcome affect interpretation.

Use `shared_loads.theory_reasoning` as needed.

For a link still missing, revise supported parts. In notes, identify the gap and ask the author a question that changes the wording. Show the best passages, locations and what each supports. Flag unverified leads. Invite the author to revise that sentence directly in the same TXT. Keep guesses out of the manuscript.

Distinguish supplied and newly found works. Use `conditional_loads.literature_library` for agreed saves, recall or highlights.

## Candidate record

List external questions in `evidence_issues` (e.g. `["finding","rationale"]`). Use one `evidence_review` note per `issue_id`, including open questions. Use PP's `paper_ids`. For web searches declare all distinct papers in `search.hits`, excluding duplicate links and nonpapers. Match by `reference` or `paper_id`. Copy `revised_span` verbatim with citations.

If the argument still depends on an old citation, retain it or reassess support. Name removed sources in the notes and explain the choice in the visible `conclusion`. Use `"removed_citations":{"Smith & Lee 2020":"dropped"}` for a deleted claim, `replaced` with a checked `citation_use`, or `open` with UNRESOLVED and visible `coverage_limit`. Use returned labels.

For `read` and `reuse`, list actual in-text uses in `citation_use`. Pair each source with its exact citation and a distinctive claim fragment in the same sentence. Omit `claim` for a single-sentence span. For notes-only evidence use [] and explain why in `conclusion`. Example note:

```json
{"issue_id":"q","question":"…","manuscript_location":"…","action":"read","search_note":"date, scope","search":{"source":"web","query":"…","status":"candidates","hits":["DOI"]},"sources":[{"source_id":"s","reference":"DOI","access_level":"excerpt","locator":"…","observed_support":"…","applicability":"…","relation":"qualifies"}],"counterevidence":"…","evidence_status":"BOUNDED","conclusion":"…","revised_span":"… (Author, 2020).","citation_use":[{"source_id":"s","claim":"…","citation":"(Author, 2020)"}],"coverage_limit":"…","stop_reason":"…"}
```

- `read` for new searches. Show each relevant reference, locator and short quote in the notes. Label abstract-only evidence. For inaccessible items use unavailable/unresolved and show the reference and reason (`applicability`). Use `reuse` without search for supplied or previously verified papers.
- `internal` for a passage grounded entirely in the manuscript. Cite the inspected text with `reference: "original"`, `access_level: "excerpt"` and its exact words. Use read/reuse for a separate table or report.
- `search` for no direct match (`not_found` for no hits, `candidates` with inspected passages for inapplicable hits).
- `blocked`: respect `barrier` = `offline` or `authorization` without searching. Use `missing_material` only for an author-only record (e.g. unpublished questionnaire). Ask for the item named in `author_material` and `coverage_limit`. Keep this separate from external literature questions in `evidence_issues`. For `access`, report the unavailable reference and reason or, if the lookup itself failed before results, give `search.source`, `search.query`, `search.status: access_failed` and the actual restriction. Never report a failed search as zero hits.

For search or blocked, keep `evidence_status` at `UNRESOLVED` and include the specific `coverage_limit` in the third part's notes. For a translation leave a blank line after the translation before the notes. Keep these records out of the revised text. On `LITERATURE_SUPPORT_REQUIRED`, address the returned issues and resubmit the same batch.
