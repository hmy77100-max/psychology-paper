import json
from pathlib import Path
import sys
import unittest
import tempfile
import subprocess

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import load_skill_resources as loader
import resource_stages
from test_resource_loader import RESOURCE_BUDGET


class OptimizationResourceTests(unittest.TestCase):
    def test_journal_deep_and_refresh_deliver_save_contract_once_not_for_light_scans(self):
        for depth in ("deep", "refresh", "light"):
            for explicit in (False, True):
                selectors = ["axes.journal_status.confirmed", "axes.depth." + depth]
                if explicit:
                    selectors.append("axes.output.journal_profile")
                result = loader.load_skill_resources(skill="journal-fit-style", selectors=selectors)
                schemas = [r for r in result.resources if "journal --save" in r.content]
                self.assertEqual(len(schemas), int(depth != "light" or explicit), selectors)
                self.assertLess(len(loader.render_text(result)), RESOURCE_BUDGET)

    def test_journal_preview_has_one_version_and_an_independent_working_directory(self):
        schema = loader.render_text(loader.load_skill_resources(skill="journal-fit-style",
            selectors=["axes.output.journal_profile"]))
        for token in ("journal --save", "APPROVE_CURRENT", "display_text", "expected_sha256",
                      "dimension", "observation", "implication", "review-body"):
            self.assertIn(token, schema)
        route = (ROOT / "skills/manuscript-writing/SKILL.md").read_text(encoding="utf-8")
        for token in ("axes.section.review-body", "journal_guidance"):
            self.assertIn(token, route)

    def test_citation_focus_reuses_journal_observations_only_on_relevant_routes(self):
        def guidance(skill, *keys):
            result = loader.load_skill_resources(skill=skill, selectors=list(keys))
            return [r for r in result.resources if "前引" in r.content and "后引" in r.content]

        journal, writing = "journal-fit-style", "manuscript-writing"
        with self.subTest(route="deep"):
            study = guidance(journal, "axes.journal_status.confirmed", "axes.depth.deep")
            self.assertEqual([r.relative_path for r in study], ["static/fragments/deep-style-study.md"])
            self.assertIn("observed_style", study[0].content)
        for task in ("local-edit", "section-rewrite", "full-manuscript"):
            with self.subTest(route=task):
                edit = guidance(writing, "axes.task." + task)
                self.assertEqual([r.relative_path for r in edit], ["references/literature-support.md"])
                focus = edit[0].content
                for cue in ("Organize evidence by claim, not by paper.", "separately for each finding",
                            "what each study contributes", "Always use parenthetical citations (后引)",
                            "defining features, dimensions and core theoretical propositions",
                            "Sources published before 2010", "Synthesized claims", "broad research design",
                            "convergent findings for the same relationship or outcome",
                            "State the supported phenomenon, relationship or theoretical proposition directly.",
                            "Group sources after each shared claim (A, 2012; B, 2016)",
                            "clause order, else oldest first", "disagreements within the synthesis",
                            "Only when none of the above parenthetical citation conditions apply",
                            "make researchers the subject (前引) for key studies or exceptions",
                            "only when it advances the argument", "On ties, favor newer work.", "No quotas."):
                    self.assertEqual(focus.count(cue), 1, cue)
                self.assertNotIn("retain their original writing style", focus)
                self.assertNotIn("The effect held in X and Y", edit[0].content)
        self.assertFalse(guidance(journal, "axes.journal_status.candidates", "axes.depth.light"))
        for task in ("confirmed-polish", "translation"):
            self.assertFalse(guidance(writing, "axes.task." + task))

    def test_revision_scope_handles_style_once_without_blocking_the_first_local_candidate(self):
        entry = (ROOT / "skills/manuscript-writing/SKILL.md").read_text(encoding="utf-8")
        for cue in ("Prioritize target journal requirements", "`observed_style`",
                    "Ask whether the author wishes to retain their original writing style.",
                    "Do not infer stylistic preferences from the draft alone.",
                    "Reuse the answer", "do not delay a local candidate"):
            self.assertEqual(entry.count(cue), 1, cue)

    def test_retrieval_to_pasted_delivery_example_is_available_only_for_ordinary_work(self):
        def instructions(task):
            return loader.render_text(loader.load_skill_resources(skill="manuscript-writing",
                selectors=["axes.task." + task, "shared_loads.candidate_format"]))
        ordinary, wording = (instructions(task) for task in ("local-edit", "confirmed-polish"))
        for field in ("source_text", "--record -", "display_text"):
            self.assertIn(field, ordinary)
        self.assertNotIn("--for-passage", ordinary)
        for field in ("--bind-passage", "--passage-key", "--issue", "paper_ids", '"hits"', '"revised_span"', '"access_level"', '"citation_use"',
                      "removed_citations", "still depends"):
            self.assertIn(field, ordinary)
            self.assertNotIn(field, wording)

    def test_unfinished_inference_handoff_stays_in_existing_literature_support(self):
        group = loader.load_skill_resources(skill="manuscript-writing",
            selectors=["conditional_loads.literature_support"])
        support = next(r.content for r in group.resources if r.relative_path.endswith("/literature-support.md"))
        self.assertNotIn("If support falls short, offer a testable prediction", support)
        for cue in ("ask the author", "what each supports", "revise that sentence", "unverified leads"):
            self.assertIn(cue, support)
        for task in ("confirmed-polish", "translation"):
            language = loader.load_skill_resources(skill="manuscript-writing", selectors=["axes.task." + task])
            self.assertNotIn("revise that sentence", loader.render_text(language))

    def test_revision_tasks_include_the_full_literature_group_even_without_a_section(self):
        skill = "manuscript-writing"
        literature = "conditional_loads.literature_support"
        complete = loader.load_skill_resources(skill=skill, selectors=[literature])
        self.assertTrue({"paragraph-logic.md", "literature-support.md", "external-evidence.md", "evidence-note.md"}
                        <= {Path(r.relative_path).name for r in complete.resources})
        for term in ("evidence_review", "evidence_issues", "observed_support", "coverage_limit"):
            self.assertIn(term, loader.render_text(complete))
        for task in ("local-edit", "section-rewrite", "full-manuscript"):
            for section in (None, "abstract", "introduction", "results", "discussion"):
                with self.subTest(task=task, section=section):
                    keys = ([f"axes.section.{section}"] if section else []) + [f"axes.task.{task}"]
                    loaded = loader.load_skill_resources(skill=skill, selectors=keys)
                    self.assertTrue(set(complete.resources).issubset(loaded.resources))
                    self.assertIn(f"static/fragments/tasks/{task}.md", [r.relative_path for r in loaded.resources])
                    repeated = loader.load_skill_resources(skill=skill, selectors=[*keys, literature, literature])
                    self.assertEqual(loaded.resources, repeated.resources)
                    self.assertEqual(len(loaded.resources), len(set(loaded.resources)))

    def test_only_explicit_language_work_stays_narrow_among_writing_tasks(self):
        skill = "manuscript-writing"
        for keys in ([], ["axes.section.introduction"],
                     ["axes.task.translation", "axes.section.discussion"],
                     ["axes.task.confirmed-polish", "axes.section.introduction"]):
            with self.subTest(selectors=keys):
                loaded = loader.load_skill_resources(skill=skill, selectors=keys)
                names = {Path(r.relative_path).name for r in loaded.resources}
                self.assertFalse({"paragraph-logic.md", "literature-support.md", "external-evidence.md", "evidence-note.md"} & names)
                if "axes.task.confirmed-polish" in keys:
                    self.assertIn("local-edit.md", names)
                self.assertIn("source span", loader.render_text(loaded))
        # Retain tighter budgets for author-confirmed polishing.
        for language, section, limit in (("chinese", "abstract", 16500),
                                         ("chinese", "introduction", 16644),
                                         ("english", "discussion", 16928)):
            keys = ["axes.task.confirmed-polish", f"axes.language.{language}", f"axes.section.{section}",
                    "shared_loads.candidate_format"]
            with self.subTest(section=section):
                self.assertLessEqual(loader.load_skill_resources(skill=skill, selectors=keys).total_chars, limit)

    def test_writing_entry_distinguishes_ordinary_and_wording_only_edits(self):
        entry = (ROOT / "skills/manuscript-writing/SKILL.md").read_text(encoding="utf-8")
        for selector in ("axes.task.local-edit", "axes.task.confirmed-polish", "conditional_loads.literature_support",
                         "--author-request", "--language-only-request", "language_entry"):
            self.assertIn(selector, entry)

    def test_reviewer_discussion_includes_literature_and_keeps_theory_optional(self):
        skill = "manuscript-writing"
        local = ["axes.task.local-edit", "axes.language.english", "axes.section.discussion",
                 "shared_loads.candidate_format"]
        theory = "shared_loads.theory_reasoning"
        focused = loader.load_skill_resources(skill=skill, selectors=local)
        combined = loader.load_skill_resources(skill=skill, selectors=[*local, theory])
        self.assertEqual(combined.resources[:-1], focused.resources)
        self.assertEqual(Path(combined.resources[-1].relative_path).name, "theory-reasoning.md")
        names = {Path(r.relative_path).name for r in focused.resources}
        self.assertTrue({"literature-support.md", "external-evidence.md"} <= names)
        self.assertNotIn("theory-reasoning.md", names)
        repeated = loader.load_skill_resources(skill=skill, selectors=[*local, theory, theory])
        self.assertEqual(repeated.resources, combined.resources)
        self.assertEqual(repeated.total_chars, sum(len(r.content) for r in combined.resources))

    def test_reviewer_comment_routes_to_a_full_inline_unit_and_an_editable_txt(self):
        def loaded(skill, selectors):
            result = loader.load_skill_resources(skill=skill, selectors=selectors)
            return "\n".join(resource.content for resource in result.resources)

        routes = loaded("psychology-paper", ["conditional_loads.ambiguous_route"])
        self.assertRegex(routes, r"(?im)^\|[^\n|]*reviewer comments[^\n|]*\| `manuscript-writing`")
        for language in ("english", "chinese", "chinese-to-english"):
            with self.subTest(language=language):
                candidate = loaded("manuscript-writing", [
                    "axes.task.local-edit", f"axes.language.{language}",
                    "axes.section.discussion", "shared_loads.candidate_format",
                ])
                for cue in ("reviewer's comment", "one argument unit at a time",
                            "reported result, construct name, or central argument",
                            "all three parts in full in chat", "plain filename without a download link",
                            "candidate --save"):
                    self.assertIn(cue, candidate)

    def test_keywords_and_focused_workflow_resources_fit_in_bounded_stages(self):
        cases = [
            ("manuscript-writing", ["axes.task.full-manuscript", "axes.language.chinese", "axes.section.keywords", "shared_loads.candidate_format"]),
            ("manuscript-writing", ["axes.task.section-rewrite", "axes.language.english", "axes.section.introduction", "conditional_loads.literature_support"]),
            ("manuscript-writing", ["axes.task.section-rewrite", "axes.language.chinese-to-english", "axes.section.discussion", "conditional_loads.bilingual_sync"]),
            ("journal-fit-style", ["axes.journal_status.confirmed", "axes.depth.deep", "conditional_loads.contribution_planning"]),
        ]
        for skill, selectors in cases:
            with self.subTest(skill=skill, selectors=selectors):
                result = loader.load_skill_resources(skill=skill, selectors=selectors)
                plan = resource_stages.build_plan(skill=skill, selectors=selectors,
                                                  context_id="focused", max_chars=RESOURCE_BUDGET)
                self.assertEqual(result.total_chars, plan["total_unique_chars"])
                if skill == "journal-fit-style":
                    self.assertLessEqual(result.total_chars, RESOURCE_BUDGET)

    def test_describe_reports_full_total_and_hashes_without_a_default_budget(self):
        plan = loader.describe_resources(skill="evidence-audit", selectors=[
            "axes.paper_type.empirical", "axes.design_tags.survey", "axes.scope.change-impact", "axes.scope.local",
            "axes.risk_threshold.all", "conditional_loads.external_evidence", "conditional_loads.revision_options",
            "conditional_loads.quality_review"])
        self.assertGreater(plan["total_chars"], 12000)
        self.assertIsNone(plan["budget"])
        self.assertIsNone(plan["first_overflow"])
        self.assertEqual(len(plan["manifest_sha256"]), 64)
        self.assertEqual(plan["total_chars"], sum(x["chars"] for x in plan["resources"]))

    def test_selector_error_lists_exact_values_without_automatic_retry(self):
        with self.assertRaises(loader.ResourceResolutionError) as caught:
            loader.load_skill_resources(skill="manuscript-writing", selectors=["axes.task.full_manuscript"])
        self.assertIn("axes.task.full-manuscript", str(caught.exception))

    def test_literature_and_framing_deliverables_have_required_behavior(self):
        writing = loader.load_skill_resources(skill="manuscript-writing", selectors=["conditional_loads.literature_support"])
        text = "\n".join(x.content for x in writing.resources)
        for phrase in ("supporting evidence", "research question", "hypotheses", "existing search authorization", "incremental value"):
            self.assertIn(phrase, text)
        self.assertIn("`conclusion`", text)
        self.assertIn("author-facing recommendation", text)

    def test_all_focused_writing_routes_fit_in_bounded_stages_or_one_language_load(self):
        manifest = json.loads((ROOT / "skills/manuscript-writing/manifest.yaml").read_text(encoding="utf-8"))
        for task in manifest["axes"]["task"]:
            for language in manifest["axes"]["language"]:
                for section in manifest["axes"]["section"]:
                    selectors = [f"axes.task.{task}", f"axes.language.{language}", f"axes.section.{section}", "shared_loads.candidate_format"]
                    with self.subTest(selectors=selectors):
                        args = dict(skill="manuscript-writing", selectors=selectors)
                        direct = loader.load_skill_resources(**args)
                        if task in ("confirmed-polish", "translation"):
                            self.assertLessEqual(direct.total_chars, RESOURCE_BUDGET)
                        else:
                            plan = resource_stages.build_plan(**args, context_id="candidate", max_chars=RESOURCE_BUDGET)
                            self.assertEqual(plan["total_unique_chars"], direct.total_chars)
        self.assertLessEqual(loader.load_skill_resources(skill="manuscript-writing", selectors=["conditional_loads.revision_checks"]).total_chars, RESOURCE_BUDGET)

    def test_describe_cli_does_not_print_instruction_bodies(self):
        result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/load_skill_resources.py"),
            "--skill", "manuscript-writing", "--select", "conditional_loads.revision_checks", "--describe"],
            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("manifest_sha256", json.loads(result.stdout))
        self.assertNotIn("# Revision checks and records", result.stdout)

    def test_duplicate_paths_are_canonicalized_and_error_reports_full_cost(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills" / "synthetic"
            skill.mkdir(parents=True)
            for name in ("a.md", "b.md", "c.md"):
                (skill / name).write_text("x" * 60, encoding="utf-8")
            (skill / "manifest.yaml").write_text(json.dumps({"skill": "synthetic", "always_load": ["./a.md", "a.md", "./b.md", "./c.md"]}), encoding="utf-8")
            plan = loader.describe_resources(skill="synthetic", selectors=[], plugin_root=root, max_chars=100)
            self.assertEqual(plan["total_chars"], 180)
            self.assertEqual(plan["first_overflow"], "b.md")
            with self.assertRaisesRegex(loader.ResourceBudgetError, "180.*100"):
                loader.load_skill_resources(skill="synthetic", selectors=[], plugin_root=root, max_chars=100)
        fit = loader.load_skill_resources(skill="journal-fit-style", selectors=["conditional_loads.contribution_planning"])
        text = "\n".join(x.content for x in fit.resources)
        for phrase in ("author's own view", "direct predecessors", "original argument", "outline"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
