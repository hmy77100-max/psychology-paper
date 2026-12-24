import copy
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import load_skill_resources as loader
from test_resource_loader import RESOURCE_BUDGET

SUPPLEMENTS = ["conditional_loads.bilingual_sync", "conditional_loads.revision_checks", "conditional_loads.literature_support"]


class ResourceStageTests(unittest.TestCase):
    def api(self):
        self.assertTrue((ROOT / "scripts/resource_stages.py").is_file(), "missing deterministic stage planner")
        return importlib.import_module("resource_stages")

    def args(self, **extra):
        return dict(skill="manuscript-writing", selectors=SUPPLEMENTS, context_id="test-context-1", **extra)

    def acknowledge(self, delivery):
        receipt = copy.deepcopy(delivery["receipt_template"])
        self.assertIs(receipt["read_complete"], False)
        receipt.update(read_complete=True, output_ref="test-output-" + str(delivery["stage_id"]))
        return receipt

    def test_language_entry_only_after_direct_read_or_completed_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            def call(*args, code=0):
                result = subprocess.run([sys.executable, "-X", "utf8", str(Path(loader.__file__)),
                    "--skill", "manuscript-writing", "--select", "axes.task.translation",
                    "--language-only-request", "只翻译。", *args], cwd=directory,
                    capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, code, result.stderr)
                return result.stdout

            key = json.loads(call().splitlines()[-1])["language_entry"]
            context = ["--context-id", "a"]
            for mode in ("--describe", "--list-selectors"):
                self.assertNotIn('"language_entry":', call(mode))
            plan = json.loads(call(*context, "--plan"))
            self.assertNotIn("language_entry", plan)
            self.assertNotIn("language_entry", json.loads(call(*context, "--check-coverage", code=1)))
            receipts = []
            path = Path(directory) / "read.json"
            for stage in plan["stages"]:
                path.write_text(json.dumps(receipts), encoding="utf-8")
                delivery = json.loads(call(*context, "--stage", str(len(receipts)), "--receipts", str(path)))
                self.assertNotIn("language_entry", delivery)
                receipts.append(self.acknowledge(delivery))
            path.write_text(json.dumps(receipts), encoding="utf-8")
            final = json.loads(call(*context, "--check-coverage", "--receipts", str(path)))
            self.assertEqual(final["language_entry"], key)

    def test_historical_exact_size_bundle_is_complete_in_one_call_or_in_stages(self):
        api = self.api()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills/manuscript-writing"
            skill.mkdir(parents=True)
            sizes = [742, 1760, 515, 531, 942, 1648, 5450, 2905]
            for i, size in enumerate(sizes):
                (skill / f"r{i}.md").write_text("x" * size, encoding="utf-8")
            manifest = {"skill": "manuscript-writing", "always_load": [f"./r{i}.md" for i in range(5)], "conditional_loads": {name.split('.')[1]: [f"./r{i+5}.md"] for i, name in enumerate(SUPPLEMENTS)}}
            (skill / "manifest.yaml").write_text(json.dumps(manifest), encoding="utf-8")
            direct = loader.load_skill_resources(skill="manuscript-writing", selectors=SUPPLEMENTS, plugin_root=root)
            self.assertEqual([len(resource.content) for resource in direct.resources], sizes)
            args = self.args(plugin_root=root)
            plan = api.build_plan(**args)
            self.assertEqual(plan["total_unique_chars"], 14493)
            self.assertEqual(direct.total_chars, plan["total_unique_chars"])
            self.assertEqual([s["chars"] for s in plan["stages"]], [4490, 1648, 5450, 2905])
            bounded_plan = api.build_plan(**args, max_chars=6000)
            self.assertEqual(bounded_plan["stages"], plan["stages"])
            receipts = []
            for stage in bounded_plan["stages"]:
                delivery = api.load_stage(**args, max_chars=6000, stage_id=stage["id"], receipts=receipts)
                self.assertEqual(delivery["status"], "DELIVERED_NOT_ACKNOWLEDGED")
                receipts.append(self.acknowledge(delivery))
            self.assertEqual(api.check_coverage(**args, max_chars=6000, receipts=receipts)["status"], "ACKNOWLEDGED")

    def test_direct_and_staged_loads_cover_the_same_selected_union(self):
        api = self.api()
        direct = loader.load_skill_resources(skill="manuscript-writing", selectors=SUPPLEMENTS)
        plan = api.build_plan(**self.args())
        self.assertEqual(plan["total_unique_chars"], direct.total_chars)
        ids = [r["path"] for s in plan["stages"] for r in s["resources"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({(ROOT / path).resolve() for path in ids}, {
            (ROOT / "skills" / "manuscript-writing" / resource.relative_path).resolve()
            for resource in direct.resources
        })

    def test_full_literature_is_in_task_context_once_even_with_explicit_literature(self):
        api = self.api()
        axes = ["axes.task.local-edit", "axes.section.introduction", "axes.language.chinese"]
        for selectors in (axes[:1], axes, ["conditional_loads.literature_support", *axes, "shared_loads.candidate_format"]):
            args = dict(skill="manuscript-writing", selectors=selectors)
            direct = loader.load_skill_resources(**args)
            info = loader.describe_resources(**args)
            self.assertFalse(any(k.startswith("task_loads") for k in info["valid_selectors"]))
            self.assertIn("axes.task.confirmed-polish", info["valid_selectors"])
            self.assertEqual(info["total_chars"], direct.total_chars)
            plan = api.build_plan(**args, context_id="argument-test")
            self.assertEqual(plan["total_unique_chars"], direct.total_chars)
            for filename in ("paragraph-logic.md", "literature-support.md", "external-evidence.md", "evidence-note.md"):
                locations = [s["name"] for s in plan["stages"] for r in s["resources"]
                             if Path(r["path"]).name == filename]
                self.assertEqual(locations, ["task-context"])
            self.assertEqual({r["sha256"] for s in plan["stages"] for r in s["resources"]},
                             {r["sha256"] for r in info["resources"]})

    def test_followup_switches_context_and_reuses_argument_guidance(self):
        api = self.api()
        receipts = []

        def read_new(selectors):
            args = dict(skill="manuscript-writing", selectors=selectors, context_id="followup")
            resources = []
            for stage in api.build_plan(**args)["stages"]:
                delivery = api.load_stage(**args, stage_id=stage["id"], receipts=receipts)
                if delivery["receipt_template"]:
                    resources.extend(Path(r["path"]).name for r in delivery["receipt_template"]["resources"])
                    receipts.append(self.acknowledge(delivery))
            self.assertEqual(api.check_coverage(**args, receipts=receipts)["status"], "ACKNOWLEDGED")
            return set(resources)

        task = "axes.task.local-edit"
        literature = {"paragraph-logic.md", "literature-support.md", "external-evidence.md", "evidence-note.md"}
        wording = read_new(["axes.task.confirmed-polish", "axes.section.abstract"])
        self.assertTrue(literature.isdisjoint(wording))
        self.assertEqual(read_new([task, "axes.section.abstract"]), literature)
        self.assertEqual(read_new([task, "axes.section.introduction"]), {"introduction.md"})
        self.assertEqual(read_new(["conditional_loads.literature_support"]), set())
        self.assertEqual(read_new([task, "axes.section.hypotheses"]), {"hypotheses.md"})
        self.assertEqual(read_new([task, "axes.section.hypotheses"]), set())

    def test_plan_and_delivery_are_not_read_coverage(self):
        api = self.api()
        api.build_plan(**self.args())
        self.assertEqual(api.check_coverage(**self.args(), receipts=[])["status"], "INCOMPLETE")
        first = api.load_stage(**self.args(), stage_id=0, receipts=[])
        self.assertEqual(api.check_coverage(**self.args(), receipts=[first["receipt_template"]])["status"], "INCOMPLETE")
        with self.assertRaisesRegex(api.ReceiptError, "predecessor"):
            api.load_stage(**self.args(), stage_id=1, receipts=[first["receipt_template"]])

    def test_context_root_and_resource_changes_invalidate_receipts(self):
        api = self.api()
        first = api.load_stage(**self.args(), stage_id=0, receipts=[])
        receipt = self.acknowledge(first)
        args = self.args()
        args["context_id"] = "new-context"
        with self.assertRaises(api.ReceiptError):
            api.check_coverage(**args, receipts=[receipt])
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills/manuscript-writing"
            skill.mkdir(parents=True)
            (skill / "core.md").write_text("original", encoding="utf-8")
            manifest = {"skill": "manuscript-writing", "always_load": ["core.md"]}
            (skill / "manifest.yaml").write_text(json.dumps(manifest), encoding="utf-8")
            args = dict(skill="manuscript-writing", selectors=[], context_id="same", plugin_root=root)
            receipt = self.acknowledge(api.load_stage(**args, stage_id=0, receipts=[]))
            (skill / "core.md").write_text("changed", encoding="utf-8")
            with self.assertRaises(api.ReceiptError):
                api.check_coverage(**args, receipts=[receipt])
            (skill / "core.md").write_text("original", encoding="utf-8")
            manifest["version"] = 2
            (skill / "manifest.yaml").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(api.ReceiptError):
                api.check_coverage(**args, receipts=[receipt])

    def test_historical_plan_receipts_still_cover_unchanged_resources(self):
        api = self.api()
        args = self.args()
        plan = api.build_plan(**args)
        historical = dict(plan, budget=12000)
        historical.pop("plan_id")
        old_plan_id = hashlib.sha256(json.dumps(historical, ensure_ascii=False, sort_keys=True,
                                                separators=(",", ":")).encode("utf-8")).hexdigest()
        receipts = []
        for stage in plan["stages"]:
            delivery = api.load_stage(**args, stage_id=stage["id"], receipts=receipts)
            receipt = self.acknowledge(delivery)
            receipt["plan_id"] = old_plan_id
            receipt["source"] = {"skill": plan["skill"], "selectors": plan["selectors"],
                                 "plugin_root": plan["plugin_root"]}
            receipts.append(receipt)
        self.assertEqual(api.check_coverage(**args, receipts=receipts)["status"], "ACKNOWLEDGED")
        for receipt in receipts:
            receipt.pop("schema")
            receipt.pop("source")
        self.assertEqual(api.check_coverage(**args, receipts=receipts)["status"], "ACKNOWLEDGED")

    def test_malformed_unknown_duplicate_and_unreferenced_receipts_fail_closed(self):
        api = self.api()
        receipt = self.acknowledge(api.load_stage(**self.args(), stage_id=0, receipts=[]))
        bad_cases = [None, {}, [None], [receipt, receipt]]
        for field, value in [("stage_id", 999), ("resources", []), ("output_ref", ""), ("read_complete", "true"), ("plan_id", "stale")]:
            changed = copy.deepcopy(receipt)
            changed[field] = value
            bad_cases.append([changed])
        for bad in bad_cases:
            with self.subTest(bad=bad):
                with self.assertRaises(api.ReceiptError):
                    api.check_coverage(**self.args(), receipts=bad)

    def test_validation_budget_accepts_24000_without_relaxing_caller_limits(self):
        api = self.api()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills/example"
            skill.mkdir(parents=True)
            source = skill / "guide.md"
            (skill / "manifest.yaml").write_text(json.dumps({
                "skill": "example", "always_load": ["guide.md", "guide.md"]
            }), encoding="utf-8")
            args = dict(skill="example", selectors=[], plugin_root=root)
            for size in (12_001, 24_000, 24_001):
                with self.subTest(size=size):
                    source.write_text("文" * size, encoding="utf-8")
                    self.assertEqual(loader.load_skill_resources(**args).total_chars, size)
                    with self.assertRaises(loader.ResourceBudgetError):
                        loader.load_skill_resources(**args, max_chars=12_000)
                    for load, extra in ((loader.load_skill_resources, {}),
                                        (api.build_plan, {"context_id": "budget"})):
                        if size > 24_000:
                            with self.assertRaises(loader.ResourceBudgetError):
                                load(**args, **extra, max_chars=RESOURCE_BUDGET)
                        else:
                            result = load(**args, **extra, max_chars=RESOURCE_BUDGET)
                            self.assertEqual(result["total_unique_chars"] if extra else result.total_chars, size)

    def test_oversize_indivisible_group_is_not_sliced(self):
        api = self.api()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills/example"
            skill.mkdir(parents=True)
            (skill / "large.md").write_text("x" * 12001, encoding="utf-8")
            (skill / "manifest.yaml").write_text(json.dumps({"skill": "example", "always_load": ["large.md"]}), encoding="utf-8")
            args = dict(skill="example", selectors=[], context_id="x", plugin_root=root)
            delivery = api.load_stage(**args, stage_id=0, receipts=[])
            self.assertEqual(delivery["chars"], 12001)
            self.assertTrue(delivery["content"].endswith("x" * 12001))

    def test_actual_full_intro_and_collaboration_state_paths_have_coverage(self):
        api = self.api()
        cases = [
            ("manuscript-writing", ["axes.task.local-edit", "axes.language.english", "axes.section.discussion", "conditional_loads.literature_support", "shared_loads.theory_reasoning", "shared_loads.theory_examples"]),
            ("manuscript-writing", ["axes.task.full-manuscript", "axes.language.chinese", "axes.section.introduction", "shared_loads.candidate_format", "conditional_loads.literature_support", "conditional_loads.revision_checks"]),
            ("psychology-paper", ["conditional_loads.collaboration", "shared_loads.authorization", "shared_loads.state_rules"]),
            ("evidence-audit", ["axes.paper_type.empirical", "axes.design_tags.survey", "axes.scope.full", "axes.risk_threshold.all", "conditional_loads.methods_review", "conditional_loads.quality_review", "conditional_loads.external_evidence"]),
        ]
        for skill, selectors in cases:
            args = dict(skill=skill, selectors=selectors, context_id="integration")
            plan = api.build_plan(**args)
            original = loader.describe_resources(skill=skill, selectors=selectors)
            self.assertEqual(plan["total_unique_chars"], original["total_chars"])
            receipts = []
            for stage in plan["stages"]:
                delivery = api.load_stage(**args, stage_id=stage["id"], receipts=receipts)
                receipts.append(self.acknowledge(delivery))
            self.assertEqual(api.check_coverage(**args, receipts=receipts)["pending_stages"], [])

    def test_cli_plan_does_not_emit_bodies_and_typo_is_classified(self):
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/load_skill_resources.py"), "--skill", "manuscript-writing"]
        result = subprocess.run(command + ["--plan", "--context-id", "cli-test", "--select", SUPPLEMENTS[0]], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plan_id", json.loads(result.stdout))
        self.assertNotIn("# Writing stance", result.stdout)
        bad = subprocess.run(command + ["--selectors", SUPPLEMENTS[0]], capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("ARGUMENT_ERROR", bad.stderr)

    def test_cli_resolution_receipt_and_budget_errors_have_no_traceback_or_bodies(self):
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/load_skill_resources.py"), "--skill", "manuscript-writing"]
        cases = [
            (["--plan", "--context-id", "x", "--select", "conditional_loads.unknown"], "RESOLUTION_ERROR"),
            (["--stage", "1", "--context-id", "x", "--select", SUPPLEMENTS[0]], "READ_RECEIPT_INVALID"),
            (["--select", SUPPLEMENTS[0], "--max-chars", "100"], "BUDGET_EXCEEDED"),
        ]
        for args, code in cases:
            with self.subTest(code=code):
                result = subprocess.run(command + args, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 2)
                self.assertIn(code, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_full_cli_journey_attestations_and_no_plugin_writes(self):
        self.api()
        before = {p: p.read_bytes() for p in [ROOT / "skills/manuscript-writing/manifest.yaml", ROOT / "scripts/load_skill_resources.py"]}
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/load_skill_resources.py"), "--skill", "manuscript-writing", "--context-id", "cli-journey"]
        for selector in SUPPLEMENTS:
            command.extend(["--select", selector])
        with tempfile.TemporaryDirectory(prefix="阶段回执-") as raw:
            receipt_path = Path(raw) / "reads.json"
            plan_result = subprocess.run(command + ["--plan"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(plan_result.returncode, 0, plan_result.stderr)
            plan = json.loads(plan_result.stdout)
            receipts = []
            for stage in plan["stages"]:
                receipt_path.write_text(json.dumps(receipts), encoding="utf-8")
                output = subprocess.run(command + ["--stage", str(stage["id"]), "--receipts", str(receipt_path)], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(output.returncode, 0, output.stderr)
                delivery = json.loads(output.stdout)
                self.assertIn("--- resource:", delivery["content"])
                receipts.append(self.acknowledge(delivery))
            receipt_path.write_text(json.dumps(receipts), encoding="utf-8")
            covered = subprocess.run(command + ["--check-coverage", "--receipts", str(receipt_path)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(covered.returncode, 0, covered.stderr)
            self.assertEqual(json.loads(covered.stdout)["status"], "ACKNOWLEDGED")
            receipts.pop()
            receipt_path.write_text(json.dumps(receipts), encoding="utf-8")
            pending = subprocess.run(command + ["--check-coverage", "--receipts", str(receipt_path)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(pending.returncode, 1)
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)

    def test_duplicate_selector_dedup_and_cross_root_invalidation(self):
        api = self.api()
        base = api.build_plan(**self.args())
        args = self.args()
        args["selectors"] = SUPPLEMENTS + [SUPPLEMENTS[0], "always_load"]
        duplicate = api.build_plan(**args)
        self.assertEqual(base["total_unique_chars"], duplicate["total_unique_chars"])
        self.assertEqual(len(base["stages"]), len(duplicate["stages"]))
        with tempfile.TemporaryDirectory() as raw:
            roots = [Path(raw) / "first", Path(raw) / "second"]
            for root in roots:
                skill = root / "skills/example"
                skill.mkdir(parents=True)
                (skill / "core.md").write_text("same", encoding="utf-8")
                (skill / "manifest.yaml").write_text(json.dumps({"skill": "example", "always_load": ["core.md"]}), encoding="utf-8")
            args = dict(skill="example", selectors=[], context_id="same", plugin_root=roots[0])
            receipt = self.acknowledge(api.load_stage(**args, stage_id=0, receipts=[]))
            args["plugin_root"] = roots[1]
            with self.assertRaises(api.ReceiptError):
                api.check_coverage(**args, receipts=[receipt])

    def test_stage_bodies_match_hashes_and_changed_selection_reuses_portable_receipts(self):
        api = self.api()
        receipts = []
        args = self.args()
        for stage in api.build_plan(**args)["stages"]:
            delivery = api.load_stage(**args, stage_id=stage["id"], receipts=receipts)
            expected = []
            for resource in stage["resources"]:
                body = (ROOT / resource["path"]).read_text(encoding="utf-8")
                self.assertEqual(len(body), resource["chars"])
                self.assertEqual(hashlib.sha256(body.encode("utf-8")).hexdigest(), resource["sha256"])
                expected.append(f"--- resource: {resource['path']} ---\n{body}")
            self.assertEqual(delivery["content"], "\n\n".join(expected))
            receipts.append(self.acknowledge(delivery))
        args["selectors"] = SUPPLEMENTS[:-1]
        self.assertEqual(api.check_coverage(**args, receipts=receipts)["status"], "ACKNOWLEDGED")
        legacy = copy.deepcopy(receipts)
        for receipt in legacy:
            receipt.pop("schema")
            receipt.pop("source")
        with self.assertRaises(api.ReceiptError):
            api.check_coverage(**args, receipts=legacy)

    def test_cli_stage_respects_caller_budget_and_rejects_mixed_modes(self):
        command = [sys.executable, "-X", "utf8", str(ROOT / "scripts/load_skill_resources.py"), "--skill", "manuscript-writing"]
        for budget in ("12000", "20000"):
            with self.subTest(budget=budget):
                result = subprocess.run(command + ["--stage", "0", "--context-id", "x", "--max-chars", budget],
                                        capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertGreater(json.loads(result.stdout)["chars"], 0)
        small = subprocess.run(command + ["--plan", "--context-id", "x", "--max-chars", "10"],
                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(small.returncode, 2)
        self.assertIn("BUDGET_EXCEEDED", small.stderr)
        for args in (["--plan"],
                     ["--stage", "0", "--plan", "--context-id", "x"], ["--context-id", "x"],
                     ["--plan", "--context-id", "x", "--receipts", "unused.json"]):
            with self.subTest(args=args):
                result = subprocess.run(command + args, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 2)
                self.assertIn("ARGUMENT_ERROR", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_oversize_multifile_conditional_group_is_not_sliced(self):
        api = self.api()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            skill = root / "skills/example"
            skill.mkdir(parents=True)
            for name, size in [("core.md", 1), ("first.md", 6000), ("second.md", 6001)]:
                (skill / name).write_text("x" * size, encoding="utf-8")
            manifest = {"skill": "example", "always_load": ["core.md"],
                        "conditional_loads": {"large": ["first.md", "second.md"]}}
            (skill / "manifest.yaml").write_text(json.dumps(manifest), encoding="utf-8")
            args = dict(skill="example", selectors=["conditional_loads.large"], context_id="x", plugin_root=root)
            core = api.load_stage(**args, stage_id=0, receipts=[])
            delivery = api.load_stage(**args, stage_id=1, receipts=[self.acknowledge(core)])
            self.assertEqual(delivery["chars"], 12001)
            self.assertEqual([r["chars"] for r in delivery["receipt_template"]["resources"]], [6000, 6001])
            self.assertEqual(delivery["content"], "--- resource: skills/example/first.md ---\n" + "x" * 6000
                             + "\n\n--- resource: skills/example/second.md ---\n" + "x" * 6001)


if __name__ == "__main__":
    unittest.main()
