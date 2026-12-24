"""Executable synthetic revision journeys; never open real manuscripts."""
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import subprocess
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import revision_check as revision
from project_state import render_json_frontmatter
import load_skill_resources as loader


class RevisionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Windows TEMP can use an 8.3 alias while the CLI reports the long form.
        self.root = Path(self.tmp.name).resolve()
        self.original = "第一段原文。\n第二段原文。"
        self.source = self.file("paper.txt", self.original)
        self.extract = self.file("extract.txt", self.original)
        self.artifact = self.file("candidate.txt", "中文原文\n" + self.original +
                                  "\n修改后中文\n合并后的候选。\n必要说明\n合并两个排版段，保留论点。")
        self.unit = {"id": "body-1", "section": "introduction", "function": "motivate question",
                     "closure": "complete rationale", "spans": [[0, len(self.original)]], "status": "PENDING"}
        self.record = {"mode": "chinese", "source": self.source,
                       "evidence_review": self.internal_review(),
                       "extraction": {**self.extract, "source_sha256": self.source["sha256"]},
                       "unit": self.unit, "artifact": self.artifact}
        self.profile = self.root / "journal.md"
        budget = {"limit": 100, "unit": "characters", "counting_scope": "main_text"}
        self.profile.write_text(render_json_frontmatter({"status": "approved", "journal_name": "Example",
            "body_budget": {**budget, "source_url": "https://example.org/guide", "verified_on": "2026-09-30"}}, "Profile"), encoding="utf-8")
        self.state = {"schema": "psychology-paper-project", "schema_version": 1,
            "project_root": str(self.root), "authoritative_manuscript": self.source["path"],
            "sources": [{"path": self.source["path"], "role": "AUTHORITATIVE"}],
            "optional_state_files": {"journal_profile": str(self.profile)},
            "journal": {"name": "Example", "status": "USER_CONFIRMED"},
            "body_budget": {**budget, "current": revision.count_text(self.original, "characters"),
                "status": "WITHIN_LIMIT", "baseline_status": "CURRENT", "baseline": {
                    **self.extract, "source_sha256": self.source["sha256"], "adoption_status": "USER_ADOPTED"}},
            "source_sha256": self.source["sha256"], "issued_candidate_ids": [],
            "framing": {"status": "AUTHOR_CONFIRMED", "statement": "bounded contribution", "author_response": "我想突出这个问题"},
            "revision": {"content_revision": 0, "units": [copy.deepcopy(self.unit),
                {"id": "abstract", "section": "abstract", "status": "PENDING"},
                {"id": "keywords", "section": "keywords", "status": "PENDING"}]}}
        self.save_state()

    def internal_review(self):
        return [{"issue_id": "local", "question": "原文如何表述？", "manuscript_location": "正文",
                 "action": "internal", "search_note": "核原稿", "counterevidence": "无", "coverage_limit": "原句",
                 "conclusion": "保留原意", "stop_reason": "无外部判断", "evidence_status": "ALIGNED",
                 "sources": [{"source_id": "a", "reference": "original", "locator": "正文",
                              "observed_support": "原文", "access_level": "excerpt",
                              "relation": "supports", "applicability": "原句"}]}]

    def translation_record(self, request):
        self.record.pop("evidence_review", None)
        self.record.update(mode="chinese-to-english", language_only_request=request,
            artifact=self.file("translated.txt", f"中文原文\n{self.original}\n修改后英文\nRevised.\n中文回译\n回译。"),
            language_entry=loader.language_entry("manuscript-writing", ["axes.task.translation"], request, self.root))
        return self.record

    def file(self, name, text):
        p = self.root / name
        p.write_text(text, encoding="utf-8")
        return {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

    def save_state(self):
        p = self.root / ".psychology-paper" / "PROJECT.md"
        p.parent.mkdir(exist_ok=True)
        p.write_text(render_json_frontmatter(self.state, "State"), encoding="utf-8")

    def test_cross_paragraph_candidate_matches_whole_logical_unit(self):
        self.assertEqual(revision.validate_candidate(self.record, self.root), [])

    def isolate_scope(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"TMPDIR": folder, "TEMP": folder, "TMP": folder,
                                                  "CODEX_THREAD_ID": "thread-A"}))
        self.enterContext(patch.object(tempfile, "tempdir", folder))
        return Path(folder)

    def language_entry(self, request, task="translation", *more):
        flags = ["--language-only-request", request] if request else []
        return subprocess.run([sys.executable, "-X", "utf8", str(Path(loader.__file__)),
            "--skill", "manuscript-writing", "--select", "axes.task." + task,
            *flags, *more], cwd=self.root,
            capture_output=True, text=True, encoding="utf-8")

    def assert_needs_evidence(self, result):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('"language_entry":', result.stdout)
        self.assertEqual(json.loads(result.stdout)["status"], "LITERATURE_SUPPORT_REQUIRED")

    def test_first_edit_always_reviews_evidence_even_for_legacy_polish_requests(self):
        for request in ("这个地方帮我改得像论文一点。", "这段是我脑电实验前面的，帮我看看怎么写顺。"):
            with self.subTest(request=request):
                result = self.language_entry(request, "wording-only")
                self.assertNotIn('"language_entry":', result.stdout)
                self.assertIn('literature-support.md', result.stdout)

    def test_confirmed_polish_needs_current_batch_confirmation_and_permission(self):
        self.isolate_scope()
        root, draft = self.pasted_candidate()
        saved = revision.save_candidate(root, draft)
        path = root / saved["path"]
        before = path.read_bytes()
        confirm, ask = "内容就按这版。", "可以，顺一下语言。"
        flags = ["--project-root", str(root), "--confirmed-batch", saved["path"],
                 "--content-confirmation", confirm]
        for request, args in ((None, flags), (ask, flags[:-2]), (ask, flags[:2])):
            result = self.language_entry(request, "confirmed-polish", *args)
            self.assertNotIn('"language_entry":', result.stdout)
            self.assertIn('literature-support.md', result.stdout)
        result = self.language_entry(ask, "confirmed-polish", *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("literature-support.md", result.stdout)
        entry = json.loads(result.stdout.splitlines()[-1])["language_entry"]
        record = {"source_text": self.original, "display_text": draft["display_text"].replace("有待", "还有待"),
                  "expected_sha256": saved["sha256"], "batch_path": saved["path"], "language_entry": entry,
                  "language_only_request": ask, "content_confirmation": confirm}
        for wrong in ({"batch_path": "other.txt"}, {"language_only_request": "下一段"},
                      {"content_confirmation": ""}, {"expected_sha256": "0"*64}, {"evidence_issues": ["new"]}):
            with self.assertRaises(revision.EvidenceRequired):
                revision.save_candidate(root, {**record, **wrong})
        self.assertEqual(path.read_bytes(), before)
        updated = revision.save_candidate(root, record)
        self.assertEqual(updated["path"], saved["path"])
        self.assertNotEqual(updated["sha256"], saved["sha256"])
        with self.assertRaises(revision.EvidenceRequired):
            revision.save_candidate(root, {**record, "expected_sha256": updated["sha256"]})

    def test_live_confirmation_offers_polish_only_for_approved_batch(self):
        self.inline_candidate()
        saved = revision.save_candidate(self.root, self.record)
        choice = {**self.record, "artifact": {"path": saved["path"], "sha256": saved["sha256"]}}
        choice.pop("display_text")
        for intent in ("ADVANCE_ONLY", "PARTIAL", "DEFER", "REJECT", "RETAIN_CURRENT"):
            self.assertNotIn("offer_polish_for", revision.propose_decision(self.root, choice, intent, "先这样"))
        approved = revision.propose_decision(self.root, choice, "APPROVE_CURRENT", "这段可以")
        self.assertEqual(approved.get("offer_polish_for"), [self.unit["id"]])
        self.assertEqual(approved["status"], "BATCH_LOCATED")
        self.assertFalse(approved["write_allowed"])
        consent = "那再顺一下。"
        result = self.language_entry(consent, "confirmed-polish", "--content-confirmation", "这段可以",
                                     "--confirmed-batch", saved["path"])
        entry = json.loads(result.stdout.splitlines()[-1])["language_entry"]
        polish = {**self.record, "batch_path": saved["path"], "expected_sha256": saved["sha256"],
                  "content_confirmation": "这段可以", "language_only_request": consent, "language_entry": entry}
        polish.pop("evidence_review")
        polish["display_text"] = polish["display_text"].replace("合并后的候选", "两段合并为一段")
        self.assertFalse(revision.validate_candidate(polish, self.root))
        batch = self.root / saved["path"]
        batch.write_bytes(batch.read_bytes().replace("合并后的候选".encode(), "作者亲手改的".encode()))
        polish["expected_sha256"] = hashlib.sha256(batch.read_bytes()).hexdigest()
        with self.assertRaisesRegex(revision.EvidenceRequired, "language_entry"):
            revision.save_candidate(self.root, polish)
        self.assertIn("作者亲手改的", batch.read_text(encoding="utf-8"))

    def test_repeat_load_cannot_downgrade_unlabelled_ordinary_edit(self):
        # D loaded local-edit with no request text, then repeated the exact
        # author message as a language exception from a separate process.
        self.isolate_scope()
        request = "帮我顺一顺引言第一段，读起来有点散。"
        for root in (self.root, self.root / "standalone"):
            root.mkdir(exist_ok=True)
            args = ["--project-root", str(root), "--select", "axes.section.introduction",
                    "--select", "shared_loads.candidate_format"]
            initial = self.language_entry(None, "local-edit", *args)
            self.assertIn("literature-support.md", initial.stdout)
            self.assert_needs_evidence(self.language_entry(request, "translation", *args))
            for task in ("wording-only", "confirmed-polish"):
                result = self.language_entry("只压缩首句。", task, *args, "--author-request", request)
                self.assertIn("literature-support.md", result.stdout)
                self.assertNotIn('"language_entry":', result.stdout)
            later = self.language_entry("只翻译这段。", "translation", *args, "--author-request", request)
            self.assertEqual(later.returncode, 0, later.stderr)
            self.assertIn("language_entry", json.loads(later.stdout.splitlines()[-1]))
            self.assert_needs_evidence(self.language_entry(request))

    def test_ordinary_scope_blocks_prior_receipt_but_not_other_work(self):
        folder = self.isolate_scope()
        request = "只翻译。"
        self.translation_record(request)
        self.assertFalse(revision.validate_candidate(self.record, self.root))
        ordinary = self.language_entry(None, "section-rewrite", "--author-request", request)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        with self.assertRaisesRegex(ValueError, "language_entry"):
            revision.save_candidate(self.root, self.record)
        decision = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "可以")
        self.assertEqual(decision["status"], "LITERATURE_SUPPORT_REQUIRED")
        self.assert_needs_evidence(self.language_entry(" " + request + "\n"))
        self.assertIn('"language_entry":', self.language_entry(request, "translation",
                      "--project-root", str(self.root.parent)).stdout)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "thread-B"}):
            self.assertIn('"language_entry":', self.language_entry(request).stdout)
        self.assert_needs_evidence(self.language_entry(request))
        db, = folder.glob("psychology-paper-*/scope.sqlite3")
        for text in (request, str(self.root), "thread-A", self.original):
            self.assertNotIn(text.encode(), db.read_bytes())
        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE ordinary_scope SET expires=0")
        conn.close()
        self.assertIn('"language_entry":', self.language_entry(request).stdout)

    def test_stage_scope_ignores_planning_and_follows_real_reads(self):
        folder = self.isolate_scope()
        request = "帮我理清这段。"
        for args in (["--describe"], ["--list-selectors"], ["--plan", "--context-id", "intent"],
                     ["--check-coverage", "--context-id", "intent"], ["--max-chars", "1"]):
            self.language_entry(None, "full-manuscript", *args)
        self.assertIn('"language_entry":', self.language_entry(request).stdout)
        self.assertFalse(list(folder.rglob("scope.sqlite3")))
        result = self.language_entry(None, "full-manuscript", "--stage", "0", "--context-id", "intent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_needs_evidence(self.language_entry(request))

    def test_no_language_exception_from_nonempty_request_alone(self):
        self.record.pop("evidence_review")
        self.record.update(language_only_request="帮我顺一顺引言第一段，读起来有点散。")
        self.record.pop("language_entry", None)
        expected = (self.root / ".psychology-paper" / "PROJECT.md").read_bytes()
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        with self.assertRaisesRegex(ValueError, "language_entry"):
            revision.save_candidate(self.root, self.record)
        self.assertEqual(expected, (self.root / ".psychology-paper" / "PROJECT.md").read_bytes())
        self.assertEqual(revision.propose_decision(self.root, self.record, "APPROVE_CURRENT",
            "可以")["status"], "LITERATURE_SUPPORT_REQUIRED")
        standalone = self.root / "isolated"
        standalone.mkdir()
        self.assertTrue(revision.validate_candidate(self.record, standalone))

    def test_only_an_explicit_language_load_can_supply_the_exception(self):
        self.isolate_scope()
        request = "第一句有点啰嗦，帮我压缩一下，后面别动。"
        for task, extra in (("local-edit", []), ("full-manuscript", []), ("section-rewrite", []),
                            ("wording-only", ["--select", "axes.task.local-edit"]),
                            ("wording-only", ["--select", "conditional_loads.literature_support"]),
                            ("wording-only", ["--select", "axes.task.translation"])):
            with self.subTest(task=task, extra=extra):
                result = self.language_entry(request, task, *extra, "--project-root", str(self.root / "mixed"))
                self.assertNotIn('"language_entry":', result.stdout)
        original = "只翻译，不改论点。"
        result = self.language_entry(original, "translation")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(original, result.stdout)
        self.assertNotIn("literature-support.md", result.stdout)
        entry = json.loads(result.stdout.splitlines()[-1])["language_entry"]
        record = {**self.record, "language_only_request": original, "language_entry": entry}
        record.pop("evidence_review")
        self.assertTrue(revision.validate_candidate(record, self.root), "translation cannot exempt Chinese edits")
        record = {**self.translation_record(original), "language_entry": entry}
        self.assertFalse(revision.validate_candidate(record, self.root))
        for wrong in ({"language_entry": "wording-only"}, {"language_entry": True},
                      {"language_only_request": "帮我顺一顺引言第一段，读起来有点散。"},
                      {"evidence_review": []}, {"evidence_issues": ["direct study"]}):
            self.assertTrue(revision.validate_candidate({**record, **wrong}, self.root))
        self.assertTrue(revision.validate_candidate(record, self.root.parent))

    def test_author_can_narrow_scope_after_an_ordinary_request(self):
        self.isolate_scope()
        original = "整理一下这段。"
        initial = self.language_entry(None, "local-edit", "--author-request", original)
        self.assertEqual(initial.returncode, 0, initial.stderr)
        self.assert_needs_evidence(self.language_entry(original))
        self.translation_record(original)
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        request = "前面先别改了。只译这段。"
        result = self.language_entry(request, "translation", "--project-root", str(self.root / "."))
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = json.loads(result.stdout.splitlines()[-1])["language_entry"]
        self.record.update(language_only_request=request, language_entry=entry)
        self.assertEqual(revision.save_candidate(self.root, self.record)["status"], "CANDIDATE_SAVED")

    def test_unreviewed_candidate_returns_full_support_before_any_write(self):
        entry = (loader.PLUGIN_ROOT / "skills/manuscript-writing/SKILL.md").read_text(encoding="utf-8")
        self.record.pop("evidence_review")
        self.record["evidence_issues"] = ["prediction"]
        self.record["read_complete"] = True
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        display = Path(self.record.pop("artifact")["path"]).read_text(encoding="utf-8")
        self.record["display_text"] = display
        self.unpositioned_candidate()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for flag in ([], ["--save"]):
            result = self.run_cli("candidate", *flag, "--record", "local-record.json")
            self.assertNotEqual(result.returncode, 0)
            body = json.loads(result.stdout)
            self.assertEqual(body["status"], "LITERATURE_SUPPORT_REQUIRED")
            self.assertIn(body["status"], entry, "Writing entry needs to handle the returned status")
            self.assertIn("prediction", str(body["errors"]))
            self.assertIn("scripts/literature_query.py", body["literature_support"])
            self.assertIn("摘要级别支持", body["literature_support"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_recorded_gap_survives_language_shortcut_and_in_place_retry(self):
        self.state["revision"]["units"][0]["evidence_issues"] = ["prediction"]
        self.save_state()
        with self.assertRaisesRegex(ValueError, "prediction"):
            revision.save_candidate(self.root, self.record)
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        self.record.pop("evidence_review")
        missing = "作者仅允许离线核对，随稿未附原始研究。"
        note = {"issue_id": "prediction", "question": "能预测行为吗？", "manuscript_location": "第一段",
                "action": "blocked", "barrier": "offline", "search_note": "只查了作者提供的目录",
                "counterevidence": "没有核到", "coverage_limit": missing, "sources": [],
                "conclusion": "现有材料只报告意向，建议把行为预测留作本文要检验的问题。", "stop_reason": "缺论文原文",
                "evidence_status": "UNRESOLVED"}
        self.record["evidence_review"] = [note]
        text = Path(self.record.pop("artifact")["path"]).read_text(encoding="utf-8")
        self.record["display_text"] = text + missing
        with self.assertRaisesRegex(ValueError, "conclusion"):
            revision.save_candidate(self.root, self.record)
        self.record["display_text"] += note["conclusion"]
        result = revision.save_candidate(self.root, self.record)
        self.assertEqual(result["status"], "CANDIDATE_SAVED")
        self.assertTrue(result["path"].startswith("10000"))
        path = self.root / result["path"]
        untouched = path.read_bytes()
        self.record.update(expected_sha256=result["sha256"], display_text=text)
        with self.assertRaisesRegex(ValueError, "prediction"):
            revision.save_candidate(self.root, self.record)
        self.assertEqual(path.read_bytes(), untouched)

    def test_unregistered_approval_cannot_skip_review_or_block_retention(self):
        choices = self.two_paragraph_decisions()
        first = choices[0]["record"]
        first.pop("evidence_review")
        for intent, record in [("APPROVE_CURRENT", first), ("BATCH", {"decisions": choices})]:
            result = revision.propose_decision(self.root, record, intent, "采用第一段，第二段保留。")
            self.assertEqual(result["status"], "LITERATURE_SUPPORT_REQUIRED")
            self.assertNotIn("proposed_state", result)
        self.assertFalse(revision.propose_decision(self.root, first, "RETAIN_CURRENT", "留原文")["errors"])

    def test_sidebar_edit_of_registered_batch_does_not_repeat_model_review(self):
        revision.save_candidate(self.root, self.record)
        self.record.pop("evidence_review")
        path = Path(self.artifact["path"])
        self.record["artifact"] = self.file(path.name, path.read_text(encoding="utf-8").replace("候选。", "作者手改。"))
        for intent in ("APPROVE_CURRENT", "ADVANCE_ONLY", "DEFER", "REJECT", "PARTIAL"):
            with self.subTest(intent=intent):
                self.assertFalse(revision.propose_decision(self.root, self.record, intent, "作者的原话")["errors"])

    def test_confirmed_legacy_binding_does_not_require_a_new_review(self):
        self.record.pop("evidence_review")
        self.state["revision"]["units"][0].update(status="APPROVED", source_sha256=self.source["sha256"],
            approved_artifact_sha256=self.artifact["sha256"], author_response="当时已选定")
        self.save_state()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "保持上一版")
        self.assertFalse(result["errors"])
        self.assertEqual(result["proposed_state"]["revision"]["units"][0]["author_response"], "当时已选定")

    def test_translation_text_alone_is_not_an_evidence_note(self):
        self.record.pop("evidence_review")
        self.record.pop("artifact")
        quote = "The test measured recall."
        review = {"issue_id": "recall", "question": "What was tested?", "manuscript_location": "§1",
                  "action": "reuse", "search_note": "Read the supplied report.", "citation_use": [],
                  "counterevidence": "None found", "coverage_limit": "one study",
                  "conclusion": "测验只记录了回忆成绩，建议将学习效果具体写成回忆成绩。", "stop_reason": "Measured outcome known",
                  "evidence_status": "BOUNDED", "sources": [{"source_id": "report", "reference": "Demo (2025)",
                  "locator": "p. 3", "observed_support": quote, "access_level": "full_text",
                  "relation": "supports", "applicability": "test outcome"}]}
        self.record.update(mode="chinese-to-english", evidence_issues=["recall"], evidence_review=[review])
        display = f"中文原文\n{self.original}\n修改后英文\nRevised.\n中文回译\n"
        note = f"Demo (2025), p. 3: {quote}"
        self.record["display_text"] = display + note
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        self.record["display_text"] = display + "回译后的正文。\n\n" + note
        self.assertIn("conclusion", str(revision.validate_candidate(self.record, self.root)))
        self.record["display_text"] += "\n" + review["conclusion"]
        self.assertFalse(revision.validate_candidate(self.record, self.root))
        self.assertEqual(revision.save_candidate(self.root, self.record)["display_text"], self.record["display_text"])

    def test_missing_original_reordered_sections_and_empty_notes_fail(self):
        for text in ["修改后中文\n候选\n必要说明\n理由", "修改后中文\n候选\n中文原文\n原文\n必要说明\n理由",
                     "中文原文\n" + self.original + "\n修改后中文\n候选\n必要说明\n"]:
            with self.subTest(text=text):
                self.record["artifact"] = self.file("candidate.txt", text)
                self.assertTrue(revision.validate_candidate(self.record, self.root))

    def test_abbreviated_original_or_stale_source_fails(self):
        self.record["artifact"] = self.file("candidate.txt", "中文原文\n第一段……\n修改后中文\n候选\n必要说明\n理由")
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        Path(self.source["path"]).write_text("changed", encoding="utf-8")
        self.assertTrue(revision.validate_candidate(self.record, self.root))

    def test_overlapping_spans_or_missing_function_fails(self):
        self.record["unit"]["spans"] = [[0, 5], [3, 8]]
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        self.record["unit"] = {**self.unit, "function": ""}
        self.assertTrue(revision.validate_candidate(self.record, self.root))

    def test_preflight_reads_actual_standard_files(self):
        self.assertEqual(revision.preflight(self.root), [])
        self.state["body_budget"]["current"] = 999
        self.save_state()
        self.assertTrue(revision.preflight(self.root))

    def test_reading_project_checks_hands_off_to_candidate_without_granting_word(self):
        before = (self.root / ".psychology-paper" / "PROJECT.md").read_bytes()
        for command in (("preflight",), ("stage", "--section", "introduction")):
            with self.subTest(command=command):
                response = self.run_cli(*command)
                self.assertEqual(response.returncode, 0, response.stdout)
                result = json.loads(response.stdout)
                self.assertEqual(result["next_action"], "CANDIDATE_TXT")
                self.assertFalse(result["authorizes_word_export"])
                self.assertTrue(result["read_only"])
                attempted = self.run_cli(*command, "--intent", "MERGE_CONFIRMED")
                self.assertNotEqual(attempted.returncode, 0)
        self.assertEqual((self.root / ".psychology-paper" / "PROJECT.md").read_bytes(), before)
        self.assertEqual(list(self.root.glob("*.docx")), [])
        self.state["body_budget"]["current"] = 999
        self.save_state()
        result = json.loads(self.run_cli("preflight").stdout)
        self.assertTrue(result["errors"])
        self.assertNotEqual(result["next_action"], "CANDIDATE_TXT")
        self.assertFalse(result["authorizes_word_export"])

    def test_preflight_normalizes_equivalent_project_path_at_api_boundary(self):
        child = self.root / "child"
        child.mkdir()
        alias = child / ".."
        self.assertNotEqual(alias, alias.resolve())
        self.assertEqual(revision.preflight(alias), [])

    def test_editable_txt_accepts_an_equivalent_project_root(self):
        child = self.root / "sub"
        child.mkdir()
        self.assertEqual(revision._batch_path(child / "..", "draft.txt"),
                         (self.root / "draft.txt").resolve())
        with self.assertRaises(ValueError):
            revision._batch_path(self.root, "sub/../draft.txt")
        with self.assertRaises(ValueError):
            revision._batch_path(self.root, ".psychology-paper/draft.txt")

    def test_live_choice_uses_same_project_for_equivalent_root_on_save_and_read(self):
        self.inline_candidate()
        saved = revision.save_candidate(self.root, self.record)
        choice = {"unit": saved["unit"], "artifact": {"path": saved["path"], "sha256": saved["sha256"]}}
        child = self.root / "sub"
        child.mkdir()
        alias = child / ".."
        with self.subTest("save"):
            revision._save_live_decision(alias, choice, "APPROVE_CURRENT", "保留这段")
            self.assertEqual(revision.read_adopted(self.root.resolve(), saved["unit"])["text"], "合并后的候选。")
        with self.subTest("read"):
            revision._save_live_decision(self.root.resolve(), choice, "APPROVE_CURRENT", "保留这段")
            self.assertEqual(revision.read_adopted(alias, saved["unit"])["text"], "合并后的候选。")

    def test_unknown_scope_unconfirmed_framing_and_unapproved_profile_block(self):
        for field in ("scope", "framing", "profile"):
            with self.subTest(field=field):
                original = copy.deepcopy(self.state)
                if field == "scope": self.state["body_budget"]["counting_scope"] = "unresolved"
                if field == "framing": self.state["framing"]["status"] = "CANDIDATE"
                if field == "profile": self.profile.write_text("not approved frontmatter", encoding="utf-8")
                self.save_state()
                self.assertTrue(revision.preflight(self.root))
                self.state = original

    def test_abstract_waits_for_body_and_keywords_for_current_abstract(self):
        self.assertTrue(revision.check_stage(self.state, "abstract"))
        self.assertTrue(revision.check_stage(self.state, "keywords"))
        self.assertEqual(revision.check_stage(self.state, "abstract", "本次只改摘要"), [])
        self.state["revision"]["units"][0].update(status="APPROVED", source_sha256=self.source["sha256"])
        self.assertEqual(revision.check_stage(self.state, "abstract"), [])
        self.state["revision"]["units"][1].update(status="APPROVED", body_revision=0, source_sha256=self.source["sha256"])
        self.assertEqual(revision.check_stage(self.state, "keywords"), [])

    def test_free_author_language_approves_and_invalidates_later_sections(self):
        self.state["revision"]["units"][1]["status"] = "APPROVED"
        self.save_state()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "这个版本合我意，往后走")
        self.assertEqual(result["errors"], [])
        state = result["proposed_state"]
        self.assertEqual(state["revision"]["units"][0]["status"], "APPROVED")
        self.assertEqual(state["revision"]["units"][1]["status"], "PENDING")
        self.assertEqual(state["body_budget"]["baseline_status"], "REFRESH_REQUIRED")
        self.assertEqual(revision.preflight(self.root), [])  # proposed state was not silently saved

    def test_partial_and_advance_do_not_approve_candidate(self):
        for intent in ("PARTIAL", "ADVANCE_ONLY", "REJECT", "DEFER"):
            result = revision.propose_decision(self.root, self.record, intent, "保留开头，后面我还想想")
            self.assertNotEqual(result.get("proposed_state", self.state)["revision"]["units"][0]["status"], "APPROVED")

    def unpositioned_candidate(self, mode="local-edit"):
        self.state.update(mode=mode, journal={"name": None, "status": "UNCONFIRMED"},
            framing={"status": "UNCONFIRMED", "statement": None, "author_response": None},
            body_budget={"limit": None, "unit": None, "counting_scope": None, "current": None, "status": "UNSET"})
        self.state["optional_state_files"]["journal_profile"] = None
        self.save_state()
        self.file("local-record.json", json.dumps(self.record, ensure_ascii=False))

    def test_local_adoption_without_journal_is_saved_retryable_and_does_not_export(self):
        self.unpositioned_candidate()
        inputs = {Path(ref["path"]): Path(ref["path"]).read_bytes()
                  for ref in (self.source, self.extract, self.artifact)}
        files = set(self.root.rglob("*"))
        args = ("decision", "--record", "local-record.json", "--intent", "APPROVE_CURRENT",
                "--author-response", "这两句就用你改的。")
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.accept_proposal(json.loads(result.stdout))
        saved = revision.load_project(self.root)
        selected = saved["revision"]["units"][0]
        self.assertEqual(selected["status"], "APPROVED")
        self.assertEqual(selected["author_response"], args[-1])
        self.assertEqual(selected["approval_binding"]["artifact"], self.artifact)
        self.assertEqual(saved["body_budget"]["status"], "UNSET")
        self.assertIsNone(saved["body_budget"]["current"])
        retry = self.run_cli(*args)
        self.assertEqual(retry.returncode, 0, retry.stdout)
        self.assertEqual(json.loads(retry.stdout)["proposed_state"], saved)
        blocked = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertNotEqual(blocked.returncode, 0, blocked.stdout)
        self.assertEqual(set(self.root.rglob("*")), files)
        for path, content in inputs.items():
            self.assertEqual(path.read_bytes(), content)

    def test_local_retention_without_journal_records_the_original_text(self):
        self.unpositioned_candidate()
        result = self.run_cli("decision", "--record", "local-record.json", "--intent", "RETAIN_CURRENT",
                              "--author-response", "这段还是保留我的原话。")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.accept_proposal(json.loads(result.stdout))
        selected = revision.load_project(self.root)["revision"]["units"][0]
        self.assertEqual(selected["status"], "RETAINED")
        self.assertEqual(selected["author_response"], "这段还是保留我的原话。")
        self.assertEqual(selected["approval_binding"]["text_sha256"], hashlib.sha256(self.original.encode()).hexdigest())
        self.assertEqual(Path(self.source["path"]).read_text(encoding="utf-8"), self.original)

    def test_local_decision_rejects_mismatched_original_and_changed_candidate(self):
        candidate = Path(self.artifact["path"])
        reviewed_text = candidate.read_text(encoding="utf-8")
        for changed_file in (False, True):
            with self.subTest(changed_file=changed_file):
                if changed_file:
                    self.record["artifact"] = self.file("candidate.txt", reviewed_text)
                    candidate.write_text(reviewed_text.replace("合并后的候选。", "作者未看到的新文字。"), encoding="utf-8")
                else:
                    self.record["artifact"] = self.file("candidate.txt", reviewed_text.replace("第一段原文。", "另一篇的原文。"))
                self.unpositioned_candidate()
                result = self.run_cli("decision", "--record", "local-record.json", "--intent", "APPROVE_CURRENT",
                                      "--author-response", "用我看到的那一版。")
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertNotIn("proposed_state", json.loads(result.stdout))
                self.assertEqual(revision.load_project(self.root)["revision"]["units"][0]["status"], "PENDING")

    def test_full_decision_and_preflight_still_require_the_journal_and_budget(self):
        self.unpositioned_candidate(mode="full")
        self.assertNotEqual(self.run_cli("preflight").returncode, 0)
        result = self.run_cli("decision", "--record", "local-record.json", "--intent", "APPROVE_CURRENT",
                              "--author-response", "就用这个版本。")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("proposed_state", json.loads(result.stdout))

    def test_local_mode_respects_an_existing_adopted_budget(self):
        self.state["mode"] = "local-edit"
        self.save_state()
        self.record["artifact"] = self.file("candidate.txt", f"中文原文\n{self.original}\n修改后中文\n"
                                            + "明显扩写。" * 50 + "\n必要说明\n添加例子。")
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "这一段可以。")
        self.assertEqual(result["status"], "COMPRESSION_REQUIRED", result)
        self.assertNotIn("proposed_state", result)

    def test_author_can_adopt_abstract_while_body_units_remain_pending(self):
        abstract = {**copy.deepcopy(self.unit), "id": "abstract", "section": "abstract",
                    "function": "summarize current findings", "counted_in_budget": False}
        self.state["revision"]["units"][1] = abstract
        self.record["unit"] = copy.deepcopy(abstract)
        self.save_state()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "采用这个摘要版本")
        self.assertEqual(result["status"], "PROPOSED")
        self.assertEqual(result["errors"], [])
        self.assertTrue(result["stage_notes"])
        self.assertEqual(result["proposed_state"]["revision"]["units"][0]["status"], "PENDING")
        self.assertEqual(result["proposed_state"]["revision"]["units"][1]["status"], "APPROVED")
        self.assertEqual(revision.load_project(self.root)["revision"]["units"][1]["status"], "PENDING")

    def test_stage_cli_reports_pending_dependencies_without_rejecting_order(self):
        result = subprocess.run([sys.executable, "-X", "utf8", str(Path(revision.__file__)),
            "stage", "--project-root", str(self.root), "--section", "abstract"],
            capture_output=True, text=True, encoding="utf-8")
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(payload["errors"], [])
        self.assertTrue(payload["stage_notes"])
        self.assertFalse(payload["scientific_verification"])

    def test_invalid_candidate_cannot_be_approved(self):
        self.record["artifact"] = self.file("candidate.txt", "修改后中文\nonly candidate")
        for intent in ("APPROVE_CURRENT", "ADVANCE_ONLY"):
            result = revision.propose_decision(self.root, self.record, intent, "可以")
            self.assertTrue(result["errors"])
            self.assertNotIn("proposed_state", result)

    def test_refresh_required_blocks_new_candidate_and_repeat_is_idempotent(self):
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "采用")
        self.state = result["proposed_state"]
        self.save_state()
        self.assertTrue(revision.preflight(self.root))
        again = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "刚才那版采用")
        self.assertEqual(again["status"], "ALREADY_APPROVED")
        self.assertEqual(again["proposed_state"]["body_budget"]["current"], self.state["body_budget"]["current"])

    def test_sync_uses_observed_version_and_keeps_translation_candidate(self):
        record = {"authorized": True, "unit_id": "body-1", "chinese": self.extract,
                  "english_based_on_sha256": "old", "chinese_status": "CANDIDATE"}
        result = revision.sync_status(record, self.root)
        self.assertEqual(result["status"], "UPDATE_CANDIDATE")
        self.assertFalse(result["write_allowed"])
        record["english_based_on_sha256"] = self.extract["sha256"]
        record["english"] = self.file("english.txt", "English candidate")
        self.assertEqual(revision.sync_status(record, self.root)["status"], "CURRENT")
        record["authorized"] = False
        self.assertEqual(revision.sync_status(record, self.root)["status"], "AUTHORIZATION_REQUIRED")

    def test_preflight_rejects_illegal_shared_state_and_empty_plan(self):
        self.state["current_action"] = {"decision_status": "CANDIDATE", "write_permission": "WRITE_ALLOWED"}
        self.save_state()
        self.assertTrue(revision.preflight(self.root))
        self.state.pop("current_action")
        self.state["revision"]["units"] = []
        self.save_state()
        self.assertTrue(revision.preflight(self.root))

    def test_counted_candidate_must_use_current_adopted_baseline(self):
        other = self.file("adopted.txt", "已经采用的不同内容。")
        self.state["body_budget"].update(current=revision.count_text("已经采用的不同内容。", "characters"),
            baseline={**other, "source_sha256": self.source["sha256"], "adoption_status": "USER_ADOPTED"})
        self.save_state()
        for intent in ("APPROVE_CURRENT", "RETAIN_CURRENT"):
            result = revision.propose_decision(self.root, self.record, intent, "按这个决定")
            self.assertTrue(result["errors"])

    def test_abstract_change_invalidates_keywords(self):
        self.unit["section"] = "abstract"
        self.state["revision"]["units"] = [copy.deepcopy(self.unit),
            {"id": "body", "section": "discussion", "status": "APPROVED", "source_sha256": self.source["sha256"]},
            {"id": "keywords", "section": "keywords", "status": "APPROVED", "source_sha256": self.source["sha256"], "body_revision": 0}]
        self.save_state()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "采用摘要")
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["proposed_state"]["revision"]["units"][2]["status"], "PENDING")

    def test_same_artifact_cannot_silently_change_retain_into_approval(self):
        result = revision.propose_decision(self.root, self.record, "RETAIN_CURRENT", "还是保留我的原文")
        self.state = result["proposed_state"]
        self.save_state()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "我改主意了，用候选")
        self.assertEqual(result["status"], "PROPOSED")
        self.assertEqual(result["proposed_state"]["revision"]["units"][0]["status"], "APPROVED")

    def two_paragraph_decisions(self):
        first, second = self.original.split("\n")
        separator = "\n\n　"
        self.original = first + separator + second
        self.source = self.file("paper.txt", self.original)
        self.extract = self.file("extract.txt", self.original)
        extraction = {**self.extract, "source_sha256": self.source["sha256"]}
        self.state["source_sha256"] = self.source["sha256"]
        self.state["body_budget"]["baseline"] = {**extraction, "adoption_status": "USER_ADOPTED"}
        units = []
        decisions = []
        for unit_id, start, original, revised, intent in (
                ("body-1", 0, first, "第一段定稿。", "APPROVE_CURRENT"),
                ("body-2", len(first + separator), second, "第二段候选。", "RETAIN_CURRENT")):
            unit = {**self.unit, "id": unit_id, "spans": [[start, start + len(original)]]}
            artifact = self.file(unit_id + ".txt",
                f"中文原文\n{original}\n修改后中文\n{revised}\n必要说明\n明确本段论点。")
            record = {"mode": "chinese", "source": self.source, "extraction": extraction,
                      "evidence_review": self.internal_review(),
                      "unit": copy.deepcopy(unit), "artifact": artifact}
            units.append(unit)
            decisions.append({"intent": intent, "record": record})
        self.state["revision"]["units"] = units
        self.save_state()
        return decisions

    def accept_proposal(self, result):
        self.assertEqual(result["errors"], [])
        self.state = result["proposed_state"]
        self.save_state()

    def test_mixed_batch_requires_separate_whole_merge_authorization(self):
        decisions = self.two_paragraph_decisions()
        source_path = Path(self.source["path"])
        original_bytes = source_path.read_bytes()
        response = "第一段用修改稿，第二段留原文。"
        proposal = revision.propose_decision(self.root, {"decisions": decisions}, "BATCH", response)
        self.assertEqual(revision.load_project(self.root), self.state)
        self.accept_proposal(proposal)
        first, second = self.state["revision"]["units"]
        self.assertEqual((first["status"], second["status"]), ("APPROVED", "RETAINED"))
        self.assertEqual([first["author_response"], second["author_response"]], [response, response])
        unauthorized = revision.merge_confirmed(self.root)
        self.assertTrue(unauthorized["errors"])
        self.assertNotIn("text", unauthorized)

        authorization = revision.authorize_merge(
            self.root, {"scope": "whole", "units": ["body-1", "body-2"]}, "按刚才的决定合成全文。")
        self.assertNotIn("text", authorization)
        self.assertEqual(revision.load_project(self.root), self.state)
        self.accept_proposal(authorization)
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第一段定稿。\n\n　第二段原文。")
        self.assertEqual(source_path.read_bytes(), original_bytes)
        self.assertEqual(revision.load_project(self.root), self.state)

    def test_selected_merge_outputs_only_the_authorized_approved_passage(self):
        decisions = self.two_paragraph_decisions()
        decisions[1]["intent"] = "APPROVE_CURRENT"
        self.accept_proposal(revision.propose_decision(
            self.root, {"decisions": decisions}, "BATCH", "这两段都用各自的修改稿。"))
        self.accept_proposal(revision.authorize_merge(
            self.root, {"scope": "selected", "units": ["body-2"]}, "这次只合并第二段。"))
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第二段候选。")

    def test_invalid_batch_returns_no_partial_proposal(self):
        first, second = self.two_paragraph_decisions()
        stale_second = copy.deepcopy(second)
        stale_second["record"]["artifact"]["sha256"] = "0" * 64
        for decisions, response in (
                ([], "采用两段。"), ([first, first], "采用第一段。"),
                ([first, second], " "), ([first, stale_second], "第一段采用，第二段保留。")):
            with self.subTest(size=len(decisions), response=response):
                result = revision.propose_decision(self.root, {"decisions": decisions}, "BATCH", response)
                self.assertTrue(result["errors"])
                self.assertNotIn("proposed_state", result)
                self.assertEqual(revision.load_project(self.root), self.state)

    def test_merge_authorization_rejects_incomplete_empty_or_duplicate_scope(self):
        decisions = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, {"decisions": decisions}, "BATCH", "第一段用修改稿，第二段留原文。"))
        for scope, ids, response in (
                ("whole", ["body-1"], "合并全文。"), ("selected", [], "合并所选段落。"),
                ("selected", ["body-1", "body-1"], "合并第一段。"), ("selected", ["body-1"], " ")):
            with self.subTest(scope=scope, ids=ids, response=response):
                result = revision.authorize_merge(self.root, {"scope": scope, "units": ids}, response)
                self.assertTrue(result["errors"])
                self.assertNotIn("proposed_state", result)
                self.assertEqual(revision.load_project(self.root), self.state)

    def test_merge_rechecks_source_and_approved_candidate_before_output(self):
        decisions = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, {"decisions": decisions}, "BATCH", "第一段用修改稿，第二段留原文。"))
        self.accept_proposal(revision.authorize_merge(
            self.root, {"scope": "whole", "units": ["body-1", "body-2"]}, "合并全文。"))
        record = decisions[0]["record"]
        for key in ("source", "artifact"):
            with self.subTest(key=key):
                path = Path(record[key]["path"])
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b" changed")
                    result = revision.merge_confirmed(self.root)
                    self.assertTrue(result["errors"])
                    self.assertNotIn("text", result)
                    self.assertEqual(path.read_bytes(), original + b" changed")
                finally:
                    path.write_bytes(original)

    def test_refreshing_the_counted_extraction_preserves_the_authorized_output(self):
        decisions = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, {"decisions": decisions}, "BATCH", "第一段用修改稿，第二段留原文。"))
        self.accept_proposal(revision.authorize_merge(
            self.root, {"scope": "whole", "units": ["body-1", "body-2"]}, "合并全文。"))
        refreshed = self.file("extract.txt", "更新后的计数文本。")
        self.assertNotEqual(refreshed["sha256"], self.extract["sha256"])
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第一段定稿。\n\n　第二段原文。")

    def test_newly_approved_version_does_not_inherit_an_earlier_merge_authorization(self):
        decisions = self.two_paragraph_decisions()
        record = decisions[0]["record"]
        record["unit"]["counted_in_budget"] = False
        self.state["revision"]["units"][0]["counted_in_budget"] = False
        self.save_state()
        self.accept_proposal(revision.propose_decision(
            self.root, record, "APPROVE_CURRENT", "采用第一段的第一版修改稿。"))
        self.accept_proposal(revision.authorize_merge(
            self.root, {"scope": "selected", "units": ["body-1"]}, "只合并第一段的第一版修改稿。"))
        new_record = {**record, "artifact": self.file("body-1-version-2.txt",
            "中文原文\n第一段原文。\n修改后中文\n第一段第二版。\n必要说明\n改用新表述。")}
        self.accept_proposal(revision.propose_decision(
            self.root, new_record, "APPROVE_CURRENT", "第一段改用第二版。"))
        result = revision.merge_confirmed(self.root)
        self.assertTrue(result["errors"])
        self.assertNotIn("text", result)
        self.accept_proposal(revision.authorize_merge(
            self.root, {"scope": "selected", "units": ["body-1"]}, "现在合并第一段的第二版。"))
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第一段第二版。")

    def test_whole_merge_can_explicitly_keep_a_pending_unit_as_original(self):
        first, _ = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, first["record"], first["intent"], "第一段用修改稿。"))
        incomplete = revision.authorize_merge(
            self.root, {"scope": "whole", "units": ["body-1"]}, "合并全文。")
        self.assertTrue(incomplete["errors"])
        self.assertNotIn("proposed_state", incomplete)
        authorization = revision.authorize_merge(
            self.root, {"scope": "whole", "units": ["body-1"], "original_units": ["body-2"]},
            "第一段用已采纳的版本，其余照原稿，合并全文。")
        self.accept_proposal(authorization)
        self.assertEqual(self.state["revision"]["units"][1]["status"], "PENDING")
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第一段定稿。\n\n　第二段原文。")

    def test_merge_authorization_rejects_caller_supplied_text(self):
        first, _ = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, first["record"], first["intent"], "第一段用修改稿。"))
        result = revision.authorize_merge(self.root,
            {"scope": "selected", "units": ["body-1"], "text": "临时添加的文本。"}, "只合并第一段。")
        self.assertTrue(result["errors"])
        self.assertNotIn("proposed_state", result)
        self.assertNotIn("text", result)

    def test_whole_merge_requires_permission_to_keep_text_outside_the_plan(self):
        first, _ = self.two_paragraph_decisions()
        self.state["revision"]["units"] = self.state["revision"]["units"][:1]
        self.save_state()
        self.accept_proposal(revision.propose_decision(
            self.root, first["record"], first["intent"], "第一段用修改稿。"))
        request = {"scope": "whole", "units": ["body-1"]}
        denied = revision.authorize_merge(self.root, request, "按确认的版本合并。")
        self.assertTrue(denied["errors"])
        self.assertNotIn("proposed_state", denied)
        self.accept_proposal(revision.authorize_merge(self.root,
            {**request, "keep_unmapped_original": True}, "第一段用已采纳版本，其余照原稿，合并全文。"))
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["errors"], [])
        self.assertEqual(merged["text"], "第一段定稿。\n\n　第二段原文。")

    def run_cli(self, command, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str(Path(revision.__file__)), command,
            "--project-root", str(self.root), *args], capture_output=True, text=True, encoding="utf-8")

    def inline_candidate(self):
        display = Path(self.record.pop("artifact")["path"]).read_text(encoding="utf-8")
        self.record["display_text"] = (display + "\n\n补充说明保留原样。  \n").replace("\n", "\r\n")

    def standalone_candidate(self):
        self.inline_candidate()
        (self.root / ".psychology-paper" / "PROJECT.md").unlink()
        (self.root / ".psychology-paper").rmdir()

    def standalone_profile(self):
        profile = self.root / ".psychology-paper" / "JOURNAL_PROFILE.md"
        profile.parent.mkdir(exist_ok=True)
        profile.write_text(render_json_frontmatter({
            "journal_name": "Example", "status": "approved", "scope": "standalone",
            "observed_style": [{"doi": "10.1111/example", "focus": "synthesis"}]},
            "Example journal style observations."), encoding="utf-8")
        return profile

    def init_with_profile(self, profile):
        created = subprocess.run([sys.executable, "-X", "utf8", "-B",
            str(Path(revision.__file__).with_name("init_project.py")), "--project-root", str(self.root),
            "--manuscript", self.source["path"], "--confirm-create", "--mode", "local-edit"],
            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        state = revision.load_project(self.root)
        self.assertEqual(state["journal"], {"name": "Example", "status": "USER_CONFIRMED"})
        self.assertEqual(revision.resolve(state["optional_state_files"]["journal_profile"], self.root), profile)
        return state

    def pasted_candidate(self):
        root = self.root / "empty"
        root.mkdir()
        limitation = "作者要求离线处理，未附原始研究。"
        conclusion = "缺少行为数据，建议保留为待检验的问题。"
        review = {"issue_id": "behavior", "question": "能预测行为吗？", "manuscript_location": "贴文首段",
                  "action": "blocked", "barrier": "offline", "search_note": "仅查看贴文",
                  "counterevidence": "无法核实", "coverage_limit": limitation, "sources": [],
                  "conclusion": conclusion, "stop_reason": "缺原始材料", "evidence_status": "UNRESOLVED"}
        display = f"中文原文\n{self.original}\n修改后中文\n这一关系有待检验。\n必要说明\n{limitation}{conclusion}\n"
        return root, {"source_text": self.original, "display_text": display.replace("\n", "\r\n"),
                      "evidence_review": [review]}

    def test_pasted_stdin_checks_and_saves_one_txt_without_source_files(self):
        root, record = self.pasted_candidate()
        command = [sys.executable, "-X", "utf8", str(Path(revision.__file__)), "candidate", "--record", "-"]

        def submit(body, *args):
            return subprocess.run([*command, *args], input=json.dumps(body, ensure_ascii=False), cwd=root,
                                  capture_output=True, text=True, encoding="utf-8")

        self.assert_needs_evidence(submit({k: v for k, v in record.items() if k != "evidence_review"}, "--save"))
        checked = submit(record)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertEqual(json.loads(checked.stdout)["status"], "CHECKED_ONLY")
        self.assertEqual(list(root.iterdir()), [])
        result = submit(record, "--save")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        saved = json.loads(result.stdout)
        self.assertEqual(saved["status"], "CANDIDATE_SAVED")
        self.assertFalse(saved["scientific_verification"])
        self.assertEqual(saved["display_text"], record["display_text"])
        path = root / saved["path"]
        self.assertEqual(list(root.iterdir()), [path])
        self.assertRegex(path.name, r"^10000-.*\.txt$")
        self.assertEqual(path.read_bytes(), record["display_text"].encode())
        self.assertEqual(saved["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_pasted_revisions_reuse_the_original_and_guard_author_edits(self):
        root, record = self.pasted_candidate()
        first = revision.save_candidate(root, record)
        path = root / first["path"]
        record["source_text"] = self.original.replace("\n", "\r\n")
        self.assertEqual(revision.save_candidate(root, record)["path"], path.name)
        edited = record["display_text"].replace("这一关系", "作者补写的关系").encode()
        path.write_bytes(edited)
        record.update(display_text=edited.decode() + "补充说明。")
        for stale in ({}, {"expected_sha256": first["sha256"]}):
            with self.assertRaisesRegex(ValueError, "author edits"):
                revision.save_candidate(root, {**record, **stale})
        self.assertEqual(path.read_bytes(), edited)
        revised = revision.save_candidate(root, {**record, "expected_sha256": hashlib.sha256(edited).hexdigest()})
        self.assertEqual(revised["path"], path.name)
        self.assertEqual(path.read_bytes(), record["display_text"].encode())
        self.assertEqual(list(root.iterdir()), [path])
        other = {**record, "source_text": "另一段。", "display_text": record["display_text"].replace(
            record["source_text"], "另一段。")}
        with self.assertRaises(ValueError):
            revision.save_candidate(root, {**other, "batch_path": path.name, "expected_sha256": revised["sha256"]})
        self.assertTrue(revision.save_candidate(root, other)["path"].startswith("10001-"))
        self.assertEqual(path.read_bytes(), record["display_text"].encode())

    def test_pasted_original_and_evidence_must_match_without_mixing_file_references(self):
        root, record = self.pasted_candidate()
        for changes in ({"source_text": "第一段原文。"}, {"source_text": None}, {"source_text": " "},
                        {"mode": "english"}, {"display_text": record["display_text"].replace("必要说明", "中文回译")},
                        *({key: self.record[key]} for key in ("source", "extraction", "unit", "artifact"))):
            with self.subTest(keys=list(changes)):
                mixed = {**record, **changes}
                self.assertTrue(revision.validate_candidate(mixed, root))
                with self.assertRaises(ValueError):
                    revision.save_candidate(root, mixed)
        with self.assertRaisesRegex(revision.EvidenceRequired, "another"):
            revision.save_candidate(root, {**record, "evidence_issues": ["another"]})
        with self.assertRaisesRegex(revision.EvidenceRequired, "conclusion"):
            revision.save_candidate(root, {**record, "display_text": record["display_text"].replace(
                record["evidence_review"][0]["conclusion"], "")})
        self.assertEqual(list(root.iterdir()), [])

    def test_pasted_text_cannot_bypass_a_project_or_an_incomplete_state_directory(self):
        root, record = self.pasted_candidate()
        (root / ".psychology-paper").mkdir()
        for project in (self.root, root):
            with self.subTest(project=project):
                before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
                self.assertTrue(revision.validate_candidate(record, project))
                with self.assertRaisesRegex(ValueError, "project"):
                    revision.save_candidate(project, record)
                self.assertEqual(before, {p: p.read_bytes() for p in project.rglob("*") if p.is_file()})

    def test_pasted_translation_preserves_the_language_entry_and_notes_checks(self):
        root, record = self.pasted_candidate()
        display = f"中文原文\n{self.original}\n修改后英文\nRevised.\n中文回译\n回译。"
        limit = record["evidence_review"][0]["coverage_limit"] + record["evidence_review"][0]["conclusion"]
        with self.assertRaisesRegex(revision.EvidenceRequired, "conclusion"):
            revision.save_candidate(root, {**record, "display_text": display + limit})
        request = "只翻译这一段，不改论点。"
        translation = {"source_text": self.original, "display_text": display, "language_only_request": request}
        with self.assertRaisesRegex(revision.EvidenceRequired, "language_entry"):
            revision.save_candidate(root, translation)
        translation["language_entry"] = loader.language_entry(
            "manuscript-writing", ["axes.task.translation"], request, root)
        saved = revision.save_candidate(root, translation)
        self.assertEqual(saved["heading"], "修改后英文")
        self.assertNotIn("mode", translation)

    def test_checked_only_returns_no_delivery_and_changes_nothing(self):
        self.inline_candidate()
        self.file("record.json", json.dumps(self.record))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = self.run_cli("candidate", "--record", "record.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(result.stdout)
        self.assertEqual(body["status"], "CHECKED_ONLY")
        self.assertTrue(body["read_only"])
        self.assertNotIn("path", body)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_project_save_returns_exact_input_including_notes_and_newlines(self):
        self.inline_candidate()
        self.file("record.json", json.dumps(self.record))
        response = self.run_cli("candidate", "--save", "--record", "record.json")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        receipt = json.loads(response.stdout)
        saved = (self.root / receipt["path"]).read_bytes()
        self.assertEqual(receipt["status"], "CANDIDATE_SAVED")
        self.assertEqual(receipt["display_text"], self.record["display_text"])
        self.assertEqual(saved, receipt["display_text"].encode())
        self.assertEqual(receipt["sha256"], hashlib.sha256(saved).hexdigest())
        self.assertEqual(revision.load_project(self.root)["revision"]["units"][0]["status"], "PENDING")

    def scope_record(self, uid, spans, revision_text):
        original = revision.passage_at_spans(self.original, spans)
        review = self.internal_review()
        review[0]["sources"][0]["observed_support"] = original.splitlines()[0]
        return dict(self.record, unit=dict(self.unit, id=uid, spans=spans), evidence_review=review,
                    display_text=f"中文原文\n{original}\n修改后中文\n{revision_text}\n必要说明\n仅核对文内记录。")

    def scope_choose(self, saved, response, **extra):
        path = self.root / saved["path"]
        item = dict(unit=saved["unit"], artifact={"path": path.name,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, **extra)
        return revision._save_live_decision(self.root, item, "APPROVE_CURRENT", response)

    def stat_selection(self):
        from test_analysis_registry import AnalysisRegistryTests
        self.standalone_candidate()
        AnalysisRegistryTests._valid_entry(self.root)
        run_path = self.root / "analysis-run.json"
        return dict(source=self.source, unit=dict(id="scores", spans=self.unit["spans"]),
                    run=dict(path=run_path.name, sha256=hashlib.sha256(run_path.read_bytes()).hexdigest()),
                    selected_results=[dict(outcome_id="x", term_id="mean", contrast_id="overall",
                                           fields=["estimate", "sd"])])

    def test_stat_selection_reopens_only_chosen_fields_and_does_not_adopt_text(self):
        selection = self.stat_selection()
        self.file("pick.json", json.dumps(selection))
        pick = self.run_cli("decision", "--intent", "APPROVE_CURRENT", "--save", "--record", "pick.json",
                            "--author-response", "用均值和标准差。")
        self.assertEqual(pick.returncode, 0, pick.stdout + pick.stderr)
        result = json.loads(pick.stdout)
        self.assertEqual(result["status"], "RESULT_FIELDS_CONFIRMED")
        self.assertFalse(result["text_adopted"])
        self.assertEqual(revision.local_choices(self.root)[1], [])
        again = self.run_cli("decision", "--intent", "READ_ADOPTED", "--unit", result["selection_id"])
        expected = {"estimate": 2, "sd": 1}
        self.assertEqual(json.loads(again.stdout)["selected_results"][0]["values"], expected)
        other = self.scope_record("outside", [[0, 5]], "另一句。")
        self.assertNotIn("confirmed_results", revision._validate_delivery(other, self.root))
        saved = revision.save_candidate(self.root, self.record)
        self.assertEqual(saved["confirmed_results"][0]["selected_results"][0]["values"], expected)
        self.assertEqual(json.loads((self.root / "analysis-run.json").read_text())["adoption_status"], "CANDIDATE")
        self.assertEqual(revision.local_choices(self.root)[1], [])
        self.init_with_profile(self.standalone_profile())
        self.assertEqual(revision.read_adopted(self.root, result["selection_id"])["selected_results"][0]["values"], expected)
        (self.root / "analysis-run.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            revision.read_adopted(self.root, result["selection_id"])

    def test_stat_selection_rejects_unknown_fields_without_recording_consent(self):
        selection = self.stat_selection()
        row = selection["selected_results"][0]
        for change in [dict(selected_results=[]), dict(selected_results=[dict(row, fields=["p"])]),
                       dict(selected_results=[dict(row, fields=["invented"])]),
                       dict(selected_results=[dict(row, values={"estimate": 88})]),
                       dict(selected_results=[dict(row, outcome_id="wrong")]),
                       dict(run=dict(selection["run"], sha256="1"*64)),
                       dict(unit=dict(id="scores", spans=[[3, 999]]))]:
            with self.assertRaises(ValueError):
                revision._save_live_decision(self.root, dict(selection, **change), "APPROVE_CURRENT", "用均值。")
        with self.assertRaises(ValueError):
            revision._save_live_decision(self.root, selection, "APPROVE_CURRENT", "")
        self.assertFalse((self.root / ".psychology-paper/choices.json").exists())

    def test_stat_selection_and_same_id_text_remain_independent(self):
        pick = self.stat_selection()
        pick["unit"]["id"] = self.unit["id"]
        receipt = revision._save_live_decision(self.root, pick, "APPROVE_CURRENT", "使用这两个数字。")
        selected = revision.save_candidate(self.root, self.record)
        self.scope_choose(selected, "这段可以")
        self.assertEqual(revision.read_adopted(self.root, self.unit["id"])["text"], "合并后的候选。")
        self.assertEqual(revision.read_adopted(self.root, receipt["selection_id"])["status"], "RESULT_FIELDS_CONFIRMED")
        pick["unit"]["id"] = "wrong-source"
        self.init_with_profile(self.standalone_profile())
        pick["source"] = self.file("different.txt", self.original)
        with self.assertRaisesRegex(ValueError, "another manuscript"):
            revision._save_live_decision(self.root, pick, "APPROVE_CURRENT", "用这些数字。")

    def test_expansion_keeps_sidebar_edits_and_adopts_only_explicitly_selected_ranges(self):
        self.standalone_candidate()
        self.original = "方法：研究对象。筛选研究。\n\n## 结果\n共五项研究。其余文字。\n\n## 讨论\n讨论照旧。"
        self.source = self.file("draft.md", self.original)
        self.record.update(source=self.source, extraction=dict(self.source, source_sha256=self.source["sha256"]))
        results = self.original.index("共五")
        first = revision.save_candidate(self.root, self.scope_record("short", [
            [self.original.index("筛选"), self.original.index("\n")], [results, results+6]], "核台账。\n\n待查。"))
        old = self.root / first["path"]
        edited = first["display_text"].replace("核台账。", "台账按报告去重。").encode()
        old.write_bytes(edited)
        expanded = self.scope_record("wide", [[0, self.original.index("\n")],
            [results, self.original.index("\n\n## 讨论")]], "方法有改动。\n\n共五篇报告。")
        with self.assertRaisesRegex(ValueError, "台账按报告去重"):
            revision.save_candidate(self.root, expanded)
        self.assertEqual(len(list(self.root.glob("?????-candidate-*.txt"))), 1)
        expanded["display_text"] = expanded["display_text"].replace("方法有改动。", "纳入成年人研究。台账按报告去重。")
        expanded.update(batch_path=old.name, expected_sha256=hashlib.sha256(edited).hexdigest())
        second = revision.save_candidate(self.root, expanded)
        self.assertEqual(second["display_text"], expanded["display_text"])
        self.assertEqual(old.read_bytes(), edited)
        self.assertNotEqual(first["path"], second["path"])
        self.assertEqual(revision.local_choices(self.root)[1], [])
        self.scope_choose(second, "这两段可以，其他照旧。")
        txt = self.root / second["path"]
        txt.write_bytes(txt.read_bytes().replace("共五篇报告。".encode(), "五篇，共四组样本。".encode()))
        request = dict(scope="whole", units=["wide"], keep_unmapped_original=True, output="merged.txt")
        for reply in ("这版可以，方法和结果就用刚才这份完整的，其他先照旧。", "这段可以，其他先照旧。",
                      "这版可以，先不合稿。", "后面再合稿吧。"):
            blocked = revision.authorize_merge(self.root, request, reply, save=True)
            self.assertEqual(blocked["status"], "MERGE_BLOCKED", blocked)
            self.assertFalse((self.root / ".psychology-paper" / "PROJECT.md").exists())
            self.assertFalse((self.root / "merged.txt").exists())
        receipt = revision.authorize_merge(self.root, request, "合成终稿吧", save=True)
        self.assertEqual(receipt["status"], "MERGE_AUTHORIZED", receipt)
        self.assertEqual(len(revision.load_project(self.root)["revision"]["units"]), 1)
        self.assertEqual(revision.merge_confirmed(self.root)["status"], "MERGED")
        self.assertEqual((self.root / "merged.txt").read_text("utf8"),
            "纳入成年人研究。台账按报告去重。\n\n## 结果\n五篇，共四组样本。\n\n## 讨论\n讨论照旧。")
        revision.snapshot(self.source, self.root)
        self.assertEqual(old.read_bytes(), edited)

    def test_partial_overlap_requires_version_bound_choice_for_either_side(self):
        self.standalone_candidate()
        first = revision.save_candidate(self.root, self.scope_record("first", [[0, 8]], "前一版。"))
        second = revision.save_candidate(self.root, self.scope_record("next", [[5, 13]], "后一版。"))
        self.assertEqual(second["overlap_choice_required"][0]["path"], first["path"])
        for take, other in [(first, second), (second, first)]:
            with self.assertRaisesRegex(ValueError, "replace_batches"):
                self.scope_choose(take, "可以。")
            with self.assertRaises(ValueError):
                self.scope_choose(take, "选这版", replace_batches=[dict(path=other["path"], sha256="0"*64)])
        self.scope_choose(first, "交叠的地方按第一份，第二份先不用。",
                          replace_batches=[dict(path=second["path"], sha256=second["sha256"])])
        self.assertEqual(revision.read_adopted(self.root, "first")["text"], "前一版。")
        self.assertEqual((self.root / second["path"]).read_bytes(), second["display_text"].encode())
        state = self.init_with_profile(self.standalone_profile())
        self.assertEqual([u["candidate_location"]["path"] for u in state["revision"]["units"]], [first["path"]])

    def test_wider_batch_cannot_take_over_a_changed_or_approved_earlier_version(self):
        self.standalone_candidate()
        first = revision.save_candidate(self.root, self.scope_record("one", [[0, 6]], "定稿内容。"))
        self.scope_choose(first, "这句话好了")
        with self.assertRaisesRegex(ValueError, "定稿内容"):
            revision.save_candidate(self.root, self.scope_record("all", [[0, 13]], "改丢了。"))
        wide = revision.save_candidate(self.root, self.scope_record("all", [[0, 13]], "定稿内容。又一段。"))
        self.assertEqual(revision.read_adopted(self.root, "one")["text"], "定稿内容。")
        old = self.root / first["path"]
        old.write_bytes(old.read_bytes().replace("定稿内容".encode(), "之后手改".encode()))
        with self.assertRaisesRegex(ValueError, "之后手改|changed"):
            self.scope_choose(wide, "整段可以")
        self.assertEqual(revision.read_adopted(self.root, "one")["text"], "之后手改。")

    def test_workspace_index_and_journal_resolve_equivalent_root_spellings(self):
        from project_state import standalone_journal, local_workspace, write_local_workspace
        self.standalone_candidate()
        self.standalone_profile()
        nested = self.root / "inside"
        nested.mkdir()
        alias = nested / ".."
        self.assertEqual(standalone_journal(alias), standalone_journal(self.root))
        before, data = local_workspace(alias)
        write_local_workspace(alias, before, data)
        self.assertEqual(data, local_workspace(self.root)[1])

    def test_indexed_delivery_is_independent_of_drive_relative_paths(self):
        self.standalone_candidate()
        record = self.scope_record("first", [[0, 8]], "改定。")
        with patch.object(revision.os.path, "relpath", side_effect=ValueError("different drives")):
            saved = revision.save_candidate(self.root, record)
        self.assertIn("path", saved, saved)
        entry = revision.local_workspace(self.root)[1]["candidates"][saved["path"]]
        self.assertTrue((self.root / entry["source"]).samefile(self.source["path"]))

    def test_indexed_locations_reject_damaged_span_and_fingerprint(self):
        self.standalone_candidate()
        saved = revision.save_candidate(self.root, self.scope_record("first", [[0, 8]], "改定。"))
        index = self.root / ".psychology-paper" / "choices.json"
        original = json.loads(index.read_text("utf8"))
        for field, value in (("spans", [[6, 4]]), ("spans", [["0", 8]]), ("spans", []),
                             ("original", "wrong"), ("source", "")):
            bad = copy.deepcopy(original)
            bad["candidates"][saved["path"]][field] = value
            index.write_text(json.dumps(bad), encoding="utf8")
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "candidate index"):
                revision.local_workspace(self.root)

    def test_indexed_delivery_distinguishes_source_and_output_in_merge_request(self):
        word = {"scope": "whole", "output": "final.docx"}
        txt = {"scope": "whole", "output": "final.txt"}
        for request, reply in ((word, "把我改好的 TXT 合成 Word 终稿。"), (txt, "将 Word 原文合成 TXT 终稿。")):
            revision._require_file_request(request, reply)
        for request, reply in ((txt, "合并第一段里的两句话。"), (txt, "只合并第一段。"),
                               (txt, "把我改好的 TXT 合成 Word 终稿。"), (word, "将 Word 原文合成 TXT 终稿。")):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                revision._require_file_request(request, reply)

    def test_indexed_adoption_reuses_verified_offsets_without_guessing_repeated_text(self):
        self.standalone_candidate()
        self.original = "相同。\n" * 10100
        self.source = self.file("draft.md", self.original)
        self.record.update(source=self.source, extraction=dict(self.source, source_sha256=self.source["sha256"]))
        start = self.original.rfind("相同。")
        part = revision.save_candidate(self.root, self.scope_record("last", [[start, start+3]], "只改最后一处。"))
        self.scope_choose(part, "保留这一处")
        request = dict(scope="whole", units=["last"], keep_unmapped_original=True, output="merged.txt")
        receipt = revision.authorize_merge(self.root, request, "合成终稿吧", save=True)
        self.assertEqual(receipt["status"], "MERGE_AUTHORIZED", receipt)
        self.assertEqual(revision.merge_confirmed(self.root)["status"], "MERGED")
        self.assertEqual((self.root / "merged.txt").read_text("utf8"), self.original[:start]+"只改最后一处。\n")

    def test_indexed_expansion_blocks_two_overlapping_adoptions_without_discarding_either_file(self):
        self.standalone_candidate()
        first = revision.save_candidate(self.root, self.scope_record("one", [[0, 6]], "保留内容。"))
        other = revision.save_candidate(self.root, self.scope_record("two", [[0, 13]], "保留内容。另一段。"))
        decisions = [{"intent":"APPROVE_CURRENT","record":dict(unit=s["unit"], artifact={
            "path":s["path"], "sha256":s["sha256"]})} for s in [other, first]]
        with self.assertRaises(ValueError):
            revision._save_live_decision(self.root, {"decisions":decisions}, "BATCH", "两个都行。")
        self.assertEqual(revision.local_choices(self.root)[1], [])
        self.assertTrue(all((self.root/s["path"]).is_file() for s in [first, other]))

    def test_standalone_save_returns_the_one_complete_txt_and_preserves_author_edits(self):
        self.standalone_candidate()
        self.file("record.json", json.dumps(self.record))
        before = set(self.root.iterdir())
        response = self.run_cli("candidate", "--save", "--record", "record.json")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        receipt = json.loads(response.stdout)
        path = self.root / receipt["path"]
        self.assertEqual(receipt["status"], "CANDIDATE_SAVED")
        self.assertFalse(receipt["scientific_verification"])
        folder = self.root / ".psychology-paper"
        self.assertEqual(set(self.root.iterdir()) - before, {path, folder})
        self.assertEqual(set(folder.iterdir()), {folder / "choices.json"})
        _, index = revision.local_workspace(self.root)
        self.assertEqual(index["approved_decisions"], [])
        self.assertEqual(index["candidates"][path.name]["spans"], self.unit["spans"])
        self.assertNotIn("合并后的候选", str(index))
        self.assertRegex(path.name, r"^10000-.*\.txt$")
        self.assertEqual(receipt["display_text"], self.record["display_text"])
        self.assertEqual(path.read_bytes(), receipt["display_text"].encode())
        self.assertEqual(receipt["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.record["unit"]["id"] = "same-passage-renamed"
        self.assertEqual(revision.save_candidate(self.root, self.record)["path"], path.name)
        edited = receipt["display_text"].replace("合并后的候选。", "作者补了一句。")
        path.write_bytes(edited.encode())
        self.record.update(display_text=edited + "新说明。")
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, self.record)
        self.record.update(expected_sha256=receipt["sha256"])
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, self.record)
        self.assertEqual(path.read_bytes(), edited.encode())
        self.record.update(expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(revision.save_candidate(self.root, self.record)["path"], path.name)
        self.assertEqual(path.read_bytes(), self.record["display_text"].encode())
        self.assertEqual(set(self.root.iterdir()) - before, {path, folder})
        self.assertEqual(revision.local_choices(self.root)[1], [])
        self.assertNotIn("作者补了一句", (folder / "choices.json").read_text(encoding="utf8"))

    def test_standalone_numbers_bind_source_path_version_and_spans(self):
        self.standalone_candidate()
        occupied = self.file("10000-mine.txt", "已有资料。")
        first = revision.save_candidate(self.root, self.record)
        self.assertTrue(first["path"].startswith("10001-"))
        self.record["unit"]["spans"] = [[0, self.original.index("\n")]]
        self.record["display_text"] = self.record["display_text"].replace("\r\n第二段原文。", "")
        second = revision.save_candidate(self.root, self.record)
        self.assertTrue(second["path"].startswith("10002-"))
        for n, text in enumerate([self.original, self.original + "新增末段。"], 3):
            self.record["source"] = self.file("other.txt", text)
            self.record["extraction"]["source_sha256"] = self.record["source"]["sha256"]
            self.assertTrue(revision.save_candidate(self.root, self.record)["path"].startswith(f"1000{n}-"))
        self.assertEqual(Path(occupied["path"]).read_text(encoding="utf-8"), "已有资料。")
        self.assertEqual((self.root / first["path"]).read_bytes(), first["display_text"].encode())

    def test_standalone_rejects_unrelated_files_even_with_their_current_digest(self):
        self.standalone_candidate()
        for target in [self.source, self.extract, self.file("other.txt", "作者的文件。")]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                revision.save_candidate(self.root, {**self.record, "batch_path": target["path"],
                                                     "expected_sha256": target["sha256"]})
            revision.snapshot(target, self.root)
        receipt = revision.save_candidate(self.root, self.record)
        path = self.root / receipt["path"]
        path.write_bytes(b"this file has been repurposed")
        self.record["expected_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, self.record)
        self.assertEqual(path.read_bytes(), b"this file has been repurposed")

    def test_standalone_validation_and_readback_must_succeed_before_delivery(self):
        self.standalone_candidate()
        before = set(self.root.iterdir())
        with self.assertRaises(revision.EvidenceRequired):
            revision.save_candidate(self.root, {**self.record, "evidence_issues": ["effect"]})
        self.assertEqual(set(self.root.iterdir()), before)
        with patch("analysis_registry.atomic_write", side_effect=lambda path, *_: path.write_bytes(b"incomplete")) as write:
            with self.assertRaisesRegex(ValueError, "changed"):
                revision.save_candidate(self.root, self.record)
        self.assertEqual(write.call_count, 1)

    def test_standalone_profile_preserves_passage_registration_and_author_edits_on_init(self):
        from review_evidence import passage_papers
        self.isolate_scope()
        os.environ.pop("PP_HOST_REVIEW", None)
        self.standalone_candidate()
        papers = [f"10.1111/test-{n}" for n in range(5)]
        passage_papers(self.root, self.original, register=papers, issue="scope")
        note = self.record["evidence_review"][0]
        note.update(issue_id="scope", question="是否支持因果推断？", action="read",
                    search_note="核对五篇研究的结果段", conclusion="仅报告相关，不在正文增加因果论断和引文。",
                    coverage_limit="仅核对结果段", stop_reason="五篇均只报告相关关系",
                    revised_span="合并后的候选。", evidence_status="BOUNDED", sources=[], citation_use=[])
        self.record["evidence_issues"] = ["scope"]
        self.record["display_text"] += note["conclusion"] + "\r\n"
        for i, doi in enumerate(papers):
            note["sources"].append({"source_id": str(i), "reference": doi, "access_level": "excerpt",
                                    "locator": "结果段", "observed_support": "两者相关", "relation": "qualifies",
                                    "applicability": "相关关系"})
            self.record["display_text"] += f"{doi} 结果段 两者相关\r\n"
        # Creating a profile must preserve the same passage scope for delivery.
        self.assertEqual(revision.validate_candidate(self.record, self.root), [])
        profile = self.standalone_profile()
        original_profile = profile.read_bytes()
        self.assertEqual(revision.validate_candidate(self.record, self.root), [])
        saved = revision.save_candidate(self.root, self.record)
        self.assertEqual(saved["retrieval_scope"]["pp_registered"], 5)
        self.assertEqual(set(profile.parent.iterdir()), {profile, profile.parent / "choices.json"})
        self.assertEqual(revision.local_choices(self.root)[1], [])
        path = self.root / saved["path"]
        self.assertEqual(path.read_bytes(), self.record["display_text"].encode())
        edited = saved["display_text"].replace("合并后的候选。", "作者改定。").encode()
        path.write_bytes(edited)
        state = self.init_with_profile(profile)
        unit, = state["revision"]["units"]
        self.assertEqual(unit["candidate_location"], {"path": saved["path"], "heading": "修改后中文"})
        self.assertEqual(unit["status"], "PENDING")
        self.assertEqual(path.read_bytes(), edited)
        # Only the ownership marker changes on promotion. A missing PROJECT.md
        # must not silently reopen a formally managed manuscript as a local edit.
        self.assertEqual(profile.read_bytes(), original_profile.replace(b'"standalone"', b'"project"'))
        (profile.parent / "PROJECT.md").unlink()
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, self.record)
        revision.snapshot(self.source, self.root)

    def test_journal_missing_preview_or_failed_first_write_does_not_block_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            directory = root / ".psychology-paper"
            record = {"journal_name": "Example", "display_text": "Preview", "observed_style": []}
            with self.assertRaises(ValueError):
                revision.save_journal(root, {"sha256": "missing"}, "APPROVE_CURRENT", "好")
            self.assertFalse(directory.exists())
            with patch("analysis_registry.atomic_write", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    revision.save_journal(root, record)
            self.assertFalse(directory.exists())
            self.assertEqual(revision.save_journal(root, record)["status"], "JOURNAL_CANDIDATE")

    def test_journal_failed_project_commit_preserves_old_approval_and_retry(self):
        from analysis_registry import atomic_write
        state_file = self.root / ".psychology-paper" / "PROJECT.md"
        active = state_file.with_name("JOURNAL_PROFILE.md")
        for previous in (None, self.profile.read_bytes()):
            with self.subTest(previous=bool(previous)):
                self.state["optional_state_files"]["journal_profile"] = str(active) if previous else None
                if previous:
                    active.write_bytes(previous)
                state_file.write_text(render_json_frontmatter(self.state, "existing"), encoding="utf-8")
                before = state_file.read_bytes()
                draft = revision.save_journal(self.root, {"journal_name":"Example", "display_text":"Read this.",
                                                          "observed_style":[]})
                args = (self.root, {"sha256":draft["sha256"]}, "APPROVE_CURRENT", "同意")
                def busy(path, *params):
                    if path == state_file:
                        raise PermissionError("locked")
                    atomic_write(path, *params)
                with patch("analysis_registry.atomic_write", side_effect=busy):
                    with self.assertRaises(PermissionError):
                        revision.save_journal(*args)
                self.assertEqual(active.read_bytes() if active.exists() else None, previous)
                self.assertEqual(state_file.read_bytes(), before)
                self.assertEqual(revision.save_journal(*args)["display_text"], draft["display_text"])

    def test_standalone_profile_can_be_inherited_before_any_local_save(self):
        self.standalone_candidate()
        state = self.init_with_profile(self.standalone_profile())
        self.assertEqual(state["revision"]["units"], [])

    def test_incomplete_or_invalid_project_cannot_be_treated_as_standalone(self):
        self.inline_candidate()
        project = self.root / ".psychology-paper" / "PROJECT.md"
        profile = project.with_name("JOURNAL_PROFILE.md")
        wrong = render_json_frontmatter({**self.state, "schema": "wrong"}, "")
        for state, kind in ((None, None), ("bad data", None), (wrong, None), (None, "legacy"),
                            (None, "draft"), ("bad data", "standalone"), (wrong, "standalone")):
            if kind == "legacy":
                profile.write_bytes(self.profile.read_bytes())
            elif kind == "draft":
                profile.write_text(render_json_frontmatter({"journal_name": "Example", "status": "draft"},
                                                          "Unconfirmed observations."), encoding="utf-8")
            elif kind == "standalone":
                self.standalone_profile()
            if state is None:
                project.unlink(missing_ok=True)
            else:
                project.write_text(state, encoding="utf-8")
            with self.subTest(state=state, profile=kind):
                before = set(self.root.rglob("*"))
                self.assertTrue(revision.validate_candidate(self.record, self.root))
                with self.assertRaises((ValueError, OSError)):
                    revision.save_candidate(self.root, self.record)
                self.assertEqual(set(self.root.rglob("*")), before)

    def test_live_batch_registers_only_its_editable_txt_location_and_reuses_it(self):
        self.unpositioned_candidate()
        first = self.run_cli("candidate", "--save", "--record", "local-record.json")
        self.assertEqual(first.returncode, 0, first.stdout)
        receipt = json.loads(first.stdout)
        unit = revision.load_project(self.root)["revision"]["units"][0]
        self.assertEqual(unit["candidate_location"], {"path": "candidate.txt", "heading": "修改后中文"})
        self.assertEqual(receipt["path"], "candidate.txt")
        self.assertEqual({p.name for p in (self.root / ".psychology-paper").iterdir()}, {"PROJECT.md"})
        candidate = self.root / receipt["path"]
        first_display = candidate.read_text(encoding="utf-8")
        candidate.write_text(first_display.replace("合并后的候选。", "作者写的。"), encoding="utf-8")
        update = {key: value for key, value in self.record.items() if key != "artifact"}
        update.update(display_text=first_display.replace("合并后的候选。", "作者写的，另加一句。"),
                      expected_sha256=receipt["sha256"])
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, update)
        self.assertIn("作者写的。", candidate.read_text(encoding="utf-8"))
        update["expected_sha256"] = hashlib.sha256(candidate.read_bytes()).hexdigest()
        self.assertEqual(revision.save_candidate(self.root, update)["path"], "candidate.txt")
        self.assertIn("作者写的，另加一句。", candidate.read_text(encoding="utf-8"))
        self.assertNotIn("candidate_versions", revision.load_project(self.root)["revision"])

    def test_different_batches_get_separate_files_and_cannot_share_a_path(self):
        self.word_project()
        def batch(n):
            record = {k: v for k, v in self.record.items() if k != "artifact"}
            unit = self.state["revision"]["units"][n]
            original = revision.passage_at_spans(self.original, unit["spans"])
            return {**record, "unit": unit, "display_text":
                    f"中文原文\n{original}\n修改后中文\n第{n + 1}批候选。\n必要说明\n修改措辞。"}
        first = revision.save_candidate(self.root, batch(0))
        second = batch(1)
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, {**second, "batch_path": first["path"]})
        first_file = self.root / first["path"]
        first_file.write_text(first["display_text"].replace("第1批候选。", "作者改后的第一批。"), encoding="utf-8")
        second_saved = revision.save_candidate(self.root, second)
        self.assertNotEqual(first["path"], second_saved["path"])
        self.assertIn("作者改后的第一批。", first_file.read_text(encoding="utf-8"))
        self.assertEqual({p.name for p in (self.root / ".psychology-paper").iterdir()}, {"PROJECT.md"})

    def local_word_choice(self):
        source, output = self.word_project()
        self.standalone_candidate()
        self.record.update(unit={**self.record["unit"], "id": "local1"},
            display_text="中文原文\n第一段原文。\n修改后中文\n第一段候选。\n必要说明\n提出改写。")
        saved = revision.save_candidate(self.root, self.record)
        path = self.root / saved["path"]
        path.write_bytes(path.read_bytes().replace("候选。".encode(), "作者手改。".encode()))
        revision._save_live_decision(self.root, {"unit": saved["unit"], "artifact": {
            "path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}},
            "APPROVE_CURRENT", "这段可以，其他先照旧。")
        request = dict(scope="whole", units=["local1"], keep_unmapped_original=True, output=output.name)
        self.file("merge.json", json.dumps(request))
        return source, path, output, request

    def try_local_merge(self, reply="合成终稿吧", *, save=True):
        return self.run_cli("decision", "--intent", "AUTHORIZE_MERGE", "--author-response", reply,
                            "--record", "merge.json", *(["--save"] if save else []))

    def test_merge_entry_standalone_reopens_author_txt_before_word_delivery(self):
        source, txt, output, _ = self.local_word_choice()
        profile = self.standalone_profile()
        original = source.read_bytes()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        preview = self.try_local_merge(save=False)
        self.assertEqual(preview.returncode, 0, preview.stdout)
        self.assertEqual(json.loads(preview.stdout)["status"], "PROPOSED")
        self.assertIn("--save", json.loads(preview.stdout)["next_action"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertEqual(revision.merge_confirmed(self.root)["status"], "MERGE_BLOCKED")
        reply = self.try_local_merge()
        self.assertEqual(reply.returncode, 0, reply.stdout)
        self.assertEqual(json.loads(reply.stdout)["status"], "MERGE_AUTHORIZED")
        self.assertFalse(output.exists())
        state = revision.load_project(self.root)
        self.assertEqual(state["journal"]["name"], "Example")
        self.assertIn("Example journal style observations.", profile.read_text(encoding="utf8"))
        unit, = state["revision"]["units"]
        approval = state["revision"]["merge_approval"]
        self.assertEqual(unit["candidate_location"]["path"], txt.name)
        self.assertEqual(unit["status"], "APPROVED")
        self.assertEqual(approval["request"]["units"], [unit["id"]])
        self.assertEqual(approval["author_response"], "合成终稿吧")
        self.assertEqual(revision.read_adopted(self.root, unit["id"])["text"], "第一段作者手改。")
        txt.write_bytes(txt.read_bytes().replace("作者手改".encode(), "作者再次手改".encode()))
        delivery = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertEqual(delivery.returncode, 0, delivery.stdout)
        self.assertEqual(json.loads(delivery.stdout)["status"], "MERGED")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(list(self.root.glob("?????-candidate-*.txt")), [txt])
        with ZipFile(output) as doc:
            xml = doc.read("word/document.xml").decode()
            self.assertIn("作者再次手改。", xml)
            self.assertIn("CITATION Demo2026", xml)
            self.assertIn("表内原值", xml)

    def test_merge_entry_declines_unverified_local_scope_without_publishing(self):
        _, txt, output, request = self.local_word_choice()
        folder = self.root / ".psychology-paper"
        prior = (folder / "choices.json").read_bytes()
        for reply, change in [("这段可以", {}), ("先不要合稿", {}), ("合成终稿吧", {"units": ["unknown"]}),
                              ("合成终稿吧", {"keep_unmapped_original": False}),
                              ("合成终稿吧", {"units": []}), ("合成终稿吧", {"output": "sample.docx"}),
                              ("合成终稿吧", {"text": "替代内容"})]:
            with self.subTest(reply=reply, change=change):
                self.file("merge.json", json.dumps({**request, **change}))
                res = self.try_local_merge(reply)
                self.assertNotEqual(res.returncode, 0, res.stdout)
                self.assertEqual(json.loads(res.stdout)["status"], "MERGE_BLOCKED")
                self.assertEqual((folder / "choices.json").read_bytes(), prior)
                self.assertFalse((folder / "PROJECT.md").exists())
                self.assertFalse(output.exists())
        self.file("merge.json", json.dumps(request))
        txt.unlink()
        self.assertNotEqual(self.try_local_merge().returncode, 0)
        self.assertFalse((folder / "PROJECT.md").exists())

    def test_merge_entry_standalone_cannot_guess_source_or_recover_changed_source(self):
        source, _, output, _ = self.local_word_choice()
        other = self.root / "another.docx"
        other.write_bytes(source.read_bytes())
        result = self.try_local_merge()
        self.assertIn("DOCX", result.stdout)
        self.assertNotEqual(result.returncode, 0)
        other.unlink()
        with ZipFile(source, "a") as z:
            z.writestr("different", "version")
        result = self.try_local_merge()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".psychology-paper/PROJECT.md").exists())
        self.assertFalse(output.exists())

    def test_merge_entry_standalone_never_includes_pending_batches(self):
        _, txt, output, request = self.local_word_choice()
        original = "第二段原文。"
        self.record.update(unit={**self.record["unit"], "id": "local2", "spans": [[7, 13]]},
            display_text=f"中文原文\n{original}\n修改后中文\n未经确认。\n必要说明\n新候选。")
        pending = revision.save_candidate(self.root, self.record)
        new_path = self.root / pending["path"]
        self.file("merge.json", json.dumps({**request, "units": [txt.stem, new_path.stem]}))
        self.assertNotEqual(self.try_local_merge().returncode, 0)
        self.assertFalse((self.root / ".psychology-paper/PROJECT.md").exists())
        self.file("merge.json", json.dumps({**request, "units": [txt.stem], "original_units": [new_path.stem]}))
        saved = self.try_local_merge()
        self.assertEqual(saved.returncode, 0, saved.stdout)
        self.assertEqual(revision.merge_confirmed(self.root)["status"], "MERGED")
        with ZipFile(output) as doc:
            xml = doc.read("word/document.xml").decode()
            self.assertNotIn("未经确认。", xml)
            self.assertIn("第二段原文。", xml)

    def test_merge_entry_standalone_rolls_back_profile_on_commit_failure(self):
        _, _, output, _ = self.local_word_choice()
        profile = self.standalone_profile()
        prior = profile.read_bytes()
        import analysis_registry
        write = analysis_registry.atomic_write
        def fail(path, contents, expected):
            if path.name == "PROJECT.md":
                raise OSError("simulated commit failure")
            return write(path, contents, expected)
        with patch("analysis_registry.atomic_write", side_effect=fail):
            args = ["decision", "--project-root", str(self.root), "--intent", "AUTHORIZE_MERGE",
                    "--record", "merge.json", "--author-response", "合成终稿吧", "--save"]
            with patch("builtins.print") as call:
                self.assertNotEqual(revision.main(args), 0)
                self.assertIn("simulated commit failure", str(call.call_args))
        self.assertFalse((profile.parent / "PROJECT.md").exists())
        self.assertEqual(profile.read_bytes(), prior)
        self.assertFalse(output.exists())
        self.assertEqual(revision.read_adopted(self.root, "local1")["text"], "第一段作者手改。")

    def test_merge_entry_standalone_does_not_fallback_from_existing_corrupt_project(self):
        _, _, output, _ = self.local_word_choice()
        p = self.root / ".psychology-paper/PROJECT.md"
        p.write_bytes(b"invalid")
        self.assertNotEqual(self.try_local_merge().returncode, 0)
        self.assertEqual(p.read_bytes(), b"invalid")
        self.assertFalse(output.exists())

    def test_choice_before_project_uses_live_txt_during_word_handoff(self):
        source, output = self.word_project()
        self.standalone_candidate()
        original = "第二段原文。"
        ref = self.file("snippet.txt", original)
        self.record.update(extraction={**ref, "source_sha256": self.source["sha256"]},
            unit={**self.unit, "id": "intro2", "spans": [[0, len(original)]]},
            display_text=f"中文原文\n{original}\n修改后中文\n建议。\n必要说明\n改写。")
        rec = revision.save_candidate(self.root, self.record)
        path = self.root / rec["path"]
        path.write_bytes(path.read_bytes().replace("建议".encode(), "作者修改".encode()))
        item = {"unit": rec["unit"], "artifact": {"path": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}
        self.file("choice.json", json.dumps(item))
        result = self.run_cli("decision", "--save", "--intent", "APPROVE_CURRENT",
                              "--record", "choice.json", "--author-response", "这段可以，其他先照旧。")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["status"], "CHOICE_RECORDED")
        self.assertFalse(output.exists())
        folder = self.root / ".psychology-paper"
        self.assertFalse((folder / "PROJECT.md").exists())
        self.assertNotIn("作者修改", (folder / "choices.json").read_text(encoding="utf8"))
        self.assertEqual(revision.read_adopted(self.root, rec["unit"])["text"], "作者修改。")
        path.write_bytes(path.read_bytes().replace("作者修改".encode(), "再次改定".encode()))
        create = subprocess.run([sys.executable, str(Path(revision.__file__).with_name("init_project.py")),
            "--project-root", str(self.root), "--manuscript", str(source),
            "--confirm-create", "--mode", "local-edit"], capture_output=True)
        self.assertEqual(create.returncode, 0, create.stderr)
        plan = revision.load_project(self.root)["revision"]
        unit, = plan["units"]
        self.assertEqual(unit["candidate_location"]["path"], path.name)
        self.assertEqual(unit["status"], "APPROVED")
        self.assertEqual(unit["spans"], [[7, 13]])
        self.assertEqual(revision.read_adopted(self.root, unit["id"])["text"], "再次改定。")
        self.assertNotIn("merge_approval", plan)
        self.assertEqual(list(self.root.glob("?????-candidate-*.txt")), [path])
        req = dict(scope="whole", units=[unit["id"]], keep_unmapped_original=True, output=output.name)
        self.file("merge.json", json.dumps(req))
        auth = self.run_cli("decision", "--save", "--intent", "AUTHORIZE_MERGE",
                            "--record", "merge.json", "--author-response", "合成终稿吧，其他照原稿。")
        self.assertEqual(auth.returncode, 0, auth.stdout)
        self.assertEqual(revision.merge_confirmed(self.root)["status"], "MERGED")
        with ZipFile(output) as archive:
            xml = archive.read("word/document.xml").decode()
            self.assertIn("再次改定。", xml)
            self.assertIn("CITATION Demo2026", xml)
            self.assertIn("表内原值", xml)

    def test_choice_failure_never_reports_adoption(self):
        self.standalone_candidate()
        rec = revision.save_candidate(self.root, self.record)
        before = revision.local_choices(self.root)
        self.file("bad.json", json.dumps({"unit": rec["unit"],
            "artifact": {"path": rec["path"], "sha256": "0"*64}}))
        fail = self.run_cli("decision", "--save", "--intent", "APPROVE_CURRENT",
                            "--record", "bad.json", "--author-response", "这段可以")
        self.assertNotEqual(fail.returncode, 0)
        self.assertEqual(json.loads(fail.stdout)["status"], "CHOICE_NOT_CONFIRMED")
        self.assertFalse(json.loads(fail.stdout)["adoption_confirmed"])
        self.assertEqual(revision.local_choices(self.root), before)
        self.assertEqual(before[1], [])

    def test_standalone_choice_missing_or_changed_txt_does_not_create_partial_project(self):
        self.standalone_candidate()
        rec = revision.save_candidate(self.root, self.record)
        path = self.root / rec["path"]
        choice = {"unit": rec["unit"], "artifact": {"path": rec["path"], "sha256": rec["sha256"]}}
        revision._save_live_decision(self.root, choice, "APPROVE_CURRENT", "这段可以")
        for mode in ("changed original", "missing"):
            with self.subTest(mode=mode):
                if mode == "missing":
                    path.unlink()
                else:
                    path.write_bytes(path.read_bytes().replace("第一段原文".encode(), "改错了".encode()))
                create = subprocess.run([sys.executable, str(Path(revision.__file__).with_name("init_project.py")),
                    "--project-root", str(self.root), "--manuscript", self.source["path"],
                    "--confirm-create"], capture_output=True)
                self.assertNotEqual(create.returncode, 0)
                self.assertFalse((self.root / ".psychology-paper/PROJECT.md").exists())
                self.assertTrue((self.root / ".psychology-paper/choices.json").exists())

    def test_local_choice_preserves_journal_and_rejects_failed_write(self):
        self.standalone_candidate()
        rec = revision.save_candidate(self.root, self.record)
        choice = {"unit": rec["unit"], "artifact": {"path": rec["path"], "sha256": rec["sha256"]}}
        with patch("analysis_registry.atomic_write", side_effect=OSError("write failed")), self.assertRaises(OSError):
            revision._save_live_decision(self.root, choice, "APPROVE_CURRENT", "这段可以")
        self.assertFalse(revision._has_project(self.root))
        profile = self.standalone_profile()
        prior = profile.read_bytes()
        with patch("analysis_registry.atomic_write", return_value=None), self.assertRaises(ValueError):
            revision._save_live_decision(self.root, choice, "APPROVE_CURRENT", "这段可以")
        with self.assertRaises(ValueError):
            revision.read_adopted(self.root, rec["unit"])
        result = revision._save_live_decision(self.root, choice, "RETAIN_CURRENT", "保留原文")
        self.assertFalse(result["adoption_confirmed"])
        self.assertEqual(revision.read_adopted(self.root, rec["unit"])["text"], self.original)
        self.assertEqual(profile.read_bytes(), prior)
        state = self.init_with_profile(profile)
        self.assertEqual(state["revision"]["units"][0]["status"], "RETAINED")

    def test_word_snippets_with_local_offsets_do_not_share_the_same_txt(self):
        self.word_project()
        self.standalone_candidate()
        def save(part):
            ref = self.file("snippet.txt", part)
            self.record.update(extraction={**ref, "source_sha256": self.source["sha256"]},
                unit={**self.unit, "spans": [[0, len(part)]]},
                display_text=f"中文原文\n{part}\n修改后中文\n建议。\n必要说明\n改写。")
            return revision.save_candidate(self.root, self.record)
        a = save("第一段原文。")
        b = save("第二段原文。")
        self.assertNotEqual(a["path"], b["path"])
        self.assertEqual(save("第一段原文。")["path"], a["path"])

    def test_handoff_live_choice_and_latest_sidebar_text_survive_reopen(self):
        self.standalone_candidate()
        first = revision.save_candidate(self.root, self.record)
        path = self.root / first["path"]
        txt = first["display_text"].replace("合并后的候选", "作者先改")
        path.write_bytes(txt.encode())
        created = subprocess.run([sys.executable, str(Path(revision.__file__).with_name("init_project.py")),
            "--project-root", str(self.root), "--manuscript", self.source["path"],
            "--confirm-create", "--mode", "local-edit"], capture_output=True)
        self.assertEqual(created.returncode, 0, created.stderr)
        update = dict(self.record, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      display_text=txt.replace("作者先改", "按作者意见改写"))
        saved = revision.save_candidate(self.root, update)
        self.assertEqual(saved["path"], first["path"])
        self.assertEqual(len(revision.load_project(self.root)["revision"]["units"]), 1)
        decision = {"unit": saved["unit"], "artifact": {"path": saved["path"], "sha256": saved["sha256"]}}
        self.file("choice.json", json.dumps(decision))
        response = self.run_cli("decision", "--intent", "APPROVE_CURRENT", "--save",
                                "--record", "choice.json", "--author-response", "这段可以")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        self.assertNotIn("merge_approval", revision.load_project(self.root)["revision"])
        self.assertFalse(revision.merge_confirmed(self.root)["status"] == "MERGED")
        path.write_bytes(saved["display_text"].replace("按作者意见改写", "作者再改").encode())
        reread = revision.read_adopted(self.root, saved["unit"])
        self.assertEqual(reread["text"], "作者再改。")
        self.assertEqual(reread["author_response"], "这段可以")
        refused = self.run_cli("decision", "--intent", "RETAIN_CURRENT", "--save", "--record",
                               "choice.json", "--author-response", "保留原稿")
        self.assertNotEqual(refused.returncode, 0)

    def test_handoff_separated_spans_preserve_middle_and_count_only_modified_text(self):
        self.word_project()
        flow = self.state["revision"]
        first, middle, last = flow["units"]
        first["spans"] += last["spans"]
        flow["units"] = [first]
        flow["merge_base"]["unit_spans"] = {first["id"]: first["spans"]}
        self.save_state()
        data = {k: v for k, v in self.record.items() if k != "artifact"}
        data["display_text"] = "中文原文\n第一段原文。\n\n表内原值\n修改后中文\n开头。\n\n末段\n必要说明\n不包括中段。"
        saved = revision.save_candidate(self.root, data)
        request = {"scope": "whole", "units": [first["id"]], "keep_unmapped_original": True}
        self.accept_proposal(revision.authorize_merge(self.root, request, "请合稿"))
        merged = revision.merge_confirmed(self.root)
        self.assertEqual(merged["text"], "开头。\n第二段原文。[1]\n末段")
        self.assertEqual(merged["body_budget"]["projected"], revision.count_text(merged["text"], "characters"))
        (self.root / saved["path"]).write_text(data["display_text"].replace("。\n\n末段", "。末段"), encoding="utf8")
        self.assertIn("part-1", str(revision.merge_confirmed(self.root)["errors"]))

    def test_handoff_review_replaces_only_selected_location_without_splitting_txt(self):
        source, output = self.word_project()
        first, second, third = self.state["revision"]["units"]
        base = {k: v for k, v in self.record.items() if k not in ("unit", "artifact")}
        request = {"scope": "whole", "units": ["part-1", "part-2"], "original_units": ["part-3"],
                   "output": str(output)}
        def show(a, b, x, y):
            return f"中文原文\n标题\n{a}\n摘要\n{b}\n修改后中文\n标题\n{x}\n摘要\n{y}\n必要说明\n核对原文。"
        plan = [dict(first, anchor="标题"), dict(second, anchor="摘要")]
        old = revision.save_candidate(self.root, dict(base, units=plan, display_text=show(
            "第一段原文。", "第二段原文。[1]", "第一段改文。", "第二段改文。[1]")))
        previous = self.root / old["path"]
        previous.write_text(old["display_text"].replace("第二段改文", "作者选择"), encoding="utf8")
        newer = dict(base, units=plan, new_batch=True,
            display_text=show("第一段改文。", "作者选择。[1]", "第一段弃用。", "第二段审改。[1]"))
        newer["evidence_review"] = self.internal_review()
        newer["evidence_review"][0]["sources"][0]["observed_support"] = "作者选择。[1]"
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, dict(newer, display_text=newer["display_text"].replace("作者选择", "漏了修改")))
        review = revision.save_candidate(self.root, newer)
        self.assertNotEqual(review["path"], old["path"])
        active = revision.load_project(self.root)["revision"]["units"]
        self.assertEqual([u["candidate_location"]["path"] for u in active[:2]], [old["path"]] * 2)
        review_path = self.root / review["path"]
        prior = {"path": review["path"], "sha256": review["sha256"]}
        revision._save_live_decision(self.root, {"unit": "part-1", "artifact": prior},
                                     "RETAIN_CURRENT", "沿用之前的标题")
        self.assertEqual(revision.read_adopted(self.root, "part-1")["text"], "第一段改文。")
        self.file("choice.json", json.dumps({"unit": "part-2", "artifact": prior}))
        result = self.run_cli("decision", "--intent", "APPROVE_CURRENT", "--save", "--record",
                              "choice.json", "--author-response", "只采用新摘要")
        self.assertEqual(result.returncode, 0, result.stdout)
        edit = dict(base, units=[plan[0]], batch_path=old["path"],
                    expected_sha256=hashlib.sha256(previous.read_bytes()).hexdigest(),
                    display_text=previous.read_text(encoding="utf8").replace("第一段改文", "第一段再改"))
        with self.assertRaises(ValueError):
            revision.save_candidate(self.root, {**edit, "display_text": edit["display_text"].replace("作者选择", "越界")})
        self.assertEqual(revision.save_candidate(self.root, edit)["path"], old["path"])
        self.accept_proposal(revision.authorize_merge(self.root, request, "合成终稿吧"))
        changed = review["display_text"].replace("第二段审改", "第二段最终修改")
        review_path.write_text(changed.replace("摘要\n第二段最终", "标题\n第二段最终"), encoding="utf8")
        self.assertIn("part-2", str(revision.merge_confirmed(self.root)["errors"]))
        self.assertFalse(output.exists())
        review_path.write_text(changed, encoding="utf8")
        previous.write_text(previous.read_text(encoding="utf8").replace("第一段再改", "第一段作者再改"), encoding="utf8")
        before = set(self.root.rglob("*.txt"))
        self.assertEqual(revision.merge_confirmed(self.root)["errors"], [])
        self.assertEqual(set(self.root.rglob("*.txt")), before)
        with ZipFile(source) as a, ZipFile(output) as b:
            expected = a.read("word/document.xml").decode().replace("原文。", "作者再改。", 1).replace("原文。", "最终修改。")
            self.assertEqual(b.read("word/document.xml").decode(), expected)

    def test_handoff_review_can_address_only_the_second_of_two_inherited_spans(self):
        self.word_project()
        flow = self.state["revision"]
        first, second, table = flow["units"]
        spans = first["spans"] + second["spans"]
        one = self.file("10000-old.txt", "中文原文\n第一段原文。\n\n第二段原文。[1]\n修改后中文\n标题改文。\n\n旧摘要。[1]\n必要说明\n改写。")
        group = dict(first, id="old", spans=spans, inherited_local=True,
                     candidate_location={"path": "10000-old.txt", "heading": "修改后中文"})
        flow.update(units=[group, table])
        flow["merge_base"]["unit_spans"] = {"old": spans, "part-3": table["spans"]}
        self.state["issued_candidate_ids"] = ["10000"]
        self.unpositioned_candidate()
        rec = {k: v for k, v in self.record.items() if k not in ("artifact", "unit")}
        rec.update(units=[second], new_batch=True, display_text="中文原文\n旧摘要。[1]\n修改后中文\n新摘要。[1]\n必要说明\n改摘要。")
        rec["evidence_review"][0]["sources"][0]["observed_support"] = "旧摘要"
        newer = revision.save_candidate(self.root, rec)
        self.assertTrue(newer["path"].startswith("10001"))
        self.assertEqual(hashlib.sha256(Path(one["path"]).read_bytes()).hexdigest(), one["sha256"])
        units = revision.load_project(self.root)["revision"]["units"]
        self.assertEqual(len(units), 3)
        self.assertEqual(units[0]["candidate_location"]["part"], 1)
        self.assertEqual(units[1]["candidate_location"]["path"], "10000-old.txt")
        self.assertEqual(units[1]["review_location"]["path"], newer["path"])
        rec.update(batch_path=newer["path"], expected_sha256=newer["sha256"],
                   display_text=rec["display_text"].replace("新摘要", "更新摘要"))
        rec.pop("new_batch")
        update = revision.save_candidate(self.root, rec)
        self.assertEqual(update["path"], newer["path"])
        self.assertEqual(len(list(self.root.glob("1*.txt"))), 2)
        choice = {"unit": units[1]["id"], "artifact": {"path": update["path"], "sha256": update["sha256"]}}
        revision._save_live_decision(self.root, choice, "APPROVE_CURRENT", "用这版摘要")
        req = {"scope": "whole", "units": [u["id"] for u in units[:2]], "original_units": [table["id"]]}
        self.accept_proposal(revision.authorize_merge(self.root, req, "请合稿"))
        self.assertEqual(revision.merge_confirmed(self.root)["text"], "标题改文。\n更新摘要。[1]\n表内原值")

    def test_handoff_ordinary_intake_can_continue_and_merge_local_work_without_invented_budget(self):
        src, out = self.word_project()
        self.standalone_candidate()
        original = revision.save_candidate(self.root, self.record)
        self.assertTrue(original["path"].startswith("10000"))
        for i in ("10001", "10002"):
            self.file(i + "-reserved.txt", "other source")
        result = subprocess.run([sys.executable, str(Path(revision.__file__).with_name("init_project.py")),
            "--project-root", str(self.root), "--manuscript", str(src),
            "--confirm-create", "--extraction", self.extract["path"]], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(revision.preflight(self.root))
        first = revision.load_project(self.root)["revision"]["units"][0]
        record = dict(self.record, unit=self.state["revision"]["units"][1],
            display_text="中文原文\n第二段原文。[1]\n修改后中文\n第二段继续。[1]\n必要说明\n只改正文。")
        self.assertTrue(revision.save_candidate(self.root, record)["path"].startswith("10003"))
        request = {"scope": "whole", "units": [first["id"], record["unit"]["id"]],
                   "keep_unmapped_original": True, "output": str(out)}
        self.accept_proposal(revision.authorize_merge(self.root, request, "合稿吧"))
        self.assertEqual(revision.merge_confirmed(self.root)["errors"], [])
        self.assertTrue(out.is_file())
        self.assertTrue(revision.preflight(self.root))

    def test_handoff_invalid_mapping_cannot_divert_an_author_decision(self):
        self.unpositioned_candidate()
        revision.save_candidate(self.root, self.record)
        state = revision.load_project(self.root)
        unit = state["revision"]["units"][0]
        unit.update(status="APPROVED", author_response="采用", source_sha256=state["source_sha256"])
        unit["candidate_location"].update(part=2, total=1)
        self.assertTrue(revision.validate_state(state, self.root))
        unit["candidate_location"] = {"path": "candidate.txt", "heading": "修改后中文"}
        unit["review_location"] = {"path": "proposed.txt", "heading": "修改后中文"}
        state["approved_decisions"] = [{"unit_id": unit["id"], "path": "proposed.txt",
                                        "status": "APPROVED", "source": "user", "author_response": "用这版"}]
        self.assertTrue(revision.validate_state(state, self.root))

    def test_live_batch_does_not_create_another_copy_of_its_adoption_binding(self):
        self.unpositioned_candidate()
        revision.save_candidate(self.root, self.record)
        child = self.root / "child"
        child.mkdir()
        result = revision.propose_decision(child / "..", self.record, "APPROVE_CURRENT", "这段可以")
        self.assertEqual(result["errors"], [])
        self.assertNotIn("approval_binding", result["proposed_state"]["revision"]["units"][0])
        unit = revision.load_project(self.root)["revision"]["units"][0]
        self.assertNotIn("approval_binding", unit)
        self.assertEqual(unit["candidate_location"]["path"], "candidate.txt")

    def test_whole_merge_checks_current_batch_text_against_adopted_counted_baseline(self):
        self.word_project()
        request = json.loads((self.root / "word-request.json").read_text(encoding="utf-8"))
        registered = revision.save_candidate(self.root, self.record)
        path = self.root / registered["path"]
        path.write_text(registered["display_text"].replace("第一段定稿。", "加长" * 61), encoding="utf-8")
        blocked = revision.authorize_merge(self.root, request, "合稿吧")
        self.assertTrue(blocked["errors"])
        self.assertIn("limit", blocked["errors"][0])
        self.assertFalse((self.root / "final.docx").exists())
        path.write_text(registered["display_text"], encoding="utf-8")
        state = revision.load_project(self.root)
        # The journal's adopted counting file already includes this revised paragraph.
        counted = self.original.replace("第一段原文。", "第一段定稿。")
        state["body_budget"]["baseline"] = {**self.file("counted.txt", counted),
            "source_sha256": self.source["sha256"], "adoption_status": "USER_ADOPTED"}
        self.state = state
        self.save_state()
        current = revision.authorize_merge(self.root, request, "请合稿")
        self.assertEqual(current["errors"], [])
        self.accept_proposal(current)
        merged = revision.merge_confirmed(self.root)
        self.assertFalse(merged["errors"], merged)
        budget = merged["body_budget"]
        self.assertEqual(budget["projected"], state["body_budget"]["current"])
        self.state["revision"]["units"][0]["spans"] = [[1, 4]]
        self.save_state()
        self.assertTrue(revision.authorize_merge(self.root, request, "请合稿")["errors"])

    def test_live_batch_keeps_explicit_holds_until_author_changes_the_choice(self):
        self.unpositioned_candidate()
        revision.save_candidate(self.root, self.record)
        for intent in ("PARTIAL", "REJECT", "DEFER"):
            with self.subTest(intent=intent):
                result = revision.propose_decision(self.root, self.record, intent, "先别用这段")
                self.assertEqual(result["errors"], [])
                self.accept_proposal(result)
                unit = revision.load_project(self.root)["revision"]["units"][0]
                self.assertEqual(unit["last_review"]["intent"], intent)
                confirmation = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "可以用这段了")
                self.assertEqual(confirmation["errors"], [])
                self.accept_proposal(confirmation)
                unit = revision.load_project(self.root)["revision"]["units"][0]
                self.assertNotIn("last_review", unit)

    def test_read_a_historical_versioned_approval_after_reopening(self):
        self.unpositioned_candidate()
        result = revision.propose_decision(self.root, self.record, "APPROVE_CURRENT", "用这一版")
        self.assertEqual(result["errors"], [])
        self.state = result["proposed_state"]
        unit = self.state["revision"]["units"][0]
        frozen = revision._approval_reference(unit["approval_binding"])
        for key in ("artifact", "extraction"):
            original = Path(frozen[key]["path"])
            path = self.root / ".psychology-paper" / (key + "-" + frozen[key]["sha256"] + ".txt")
            path.write_bytes(original.read_bytes())
            frozen[key]["path"] = str(path.relative_to(self.root))
            unit["approval_binding"][key]["path"] = frozen[key]["path"]
        unit["approved_candidate_version"] = "10000.v1"
        self.state["revision"]["candidate_versions"] = {"10000.v1": frozen}
        self.save_state()
        Path(self.artifact["path"]).unlink()
        response = self.run_cli("decision", "--intent", "READ_ADOPTED", "--unit", self.unit["id"])
        self.assertEqual(response.returncode, 0, response.stdout)
        receipt = json.loads(response.stdout)
        self.assertEqual((receipt["version"], receipt["text"], receipt["author_response"]),
                         ("10000.v1", "合并后的候选。", "用这一版"))

    def test_saving_a_previously_numbered_candidate_reuses_its_existing_id(self):
        display = Path(self.artifact["path"]).read_text(encoding="utf-8")
        numbered_file = self.file("10000-review.txt", display)
        for inline in (False, True):
            with self.subTest(inline=inline):
                self.state["issued_candidate_ids"] = ["10000"]
                self.unpositioned_candidate()
                record = {key: value for key, value in self.record.items() if key != "artifact"}
                if inline:
                    record.update(display_text=display, candidate_id="10000")
                else:
                    record["artifact"] = numbered_file
                self.file("numbered.json", json.dumps(record, ensure_ascii=False))
                result = self.run_cli("candidate", "--save", "--record", "numbered.json")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(Path(json.loads(result.stdout)["path"]).name.startswith("10000-"))
                self.assertEqual(revision.load_project(self.root)["issued_candidate_ids"], ["10000"])

    def test_save_rejects_an_inaccurate_display_or_a_source_changed_before_adoption(self):
        self.unpositioned_candidate()
        without_artifact = {key: value for key, value in self.record.items() if key != "artifact"}
        display = Path(self.artifact["path"]).read_text(encoding="utf-8")
        for incorrect in (display.replace("第一段原文。", "另一个原句。"), "只有一份改文。"):
            with self.subTest(incorrect=incorrect):
                self.file("bad.json", json.dumps({**without_artifact, "display_text": incorrect}, ensure_ascii=False))
                refused = self.run_cli("candidate", "--save", "--record", "bad.json")
                self.assertNotEqual(refused.returncode, 0, refused.stdout)
                self.assertNotIn("version", json.loads(refused.stdout))
        saved = self.run_cli("candidate", "--save", "--record", "local-record.json")
        self.assertEqual(saved.returncode, 0, saved.stdout + saved.stderr)
        Path(self.source["path"]).write_text("作者在别处换了底稿。", encoding="utf-8")
        response = self.run_cli("candidate", "--save", "--record", "local-record.json")
        self.assertNotEqual(response.returncode, 0, response.stdout)
        self.assertEqual(revision.load_project(self.root)["revision"]["units"][0]["status"], "PENDING")

    def word_project(self, *, document_tail="原文。"):
        """A real single-image DOCX with formatted text, a live citation field and a table."""
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        package = "http://schemas.openxmlformats.org/package/2006/relationships"
        drawing = "http://schemas.openxmlformats.org/drawingml/2006"
        source = self.root / "sample.docx"
        parts = {
            "[Content_Types].xml": """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
              <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
              <Default Extension="png" ContentType="image/png"/>
              <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
            </Types>""",
            "_rels/.rels": f'<Relationships xmlns="{package}"><Relationship Id="rIdDoc" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
            "word/_rels/document.xml.rels": f'<Relationships xmlns="{package}"><Relationship Id="rIdImage" Type="{rel}/image" Target="media/image.png"/></Relationships>',
            "word/media/image.png": base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"),
            "word/document.xml": f"""<w:document xmlns:w="{w}" xmlns:r="{rel}" xmlns:wp="{drawing}/wordprocessingDrawing"
              xmlns:pic="{drawing}/picture" xmlns:a="{drawing}/main"><w:body>
              <w:p><w:pPr><w:keepNext/></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>第一段</w:t></w:r><w:r><w:t>{document_tail}</w:t></w:r></w:p>
              <w:p><w:r><w:t>第二段原文。</w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r>
                <w:r><w:instrText xml:space="preserve"> CITATION Demo2026 </w:instrText></w:r>
                <w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>[1]</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>
                <w:r><w:drawing><wp:inline><wp:extent cx="9525" cy="9525"/><wp:docPr id="1" name="Test figure"/>
                  <a:graphic><a:graphicData uri="{drawing}/picture"><pic:pic>
                  <pic:nvPicPr><pic:cNvPr id="1" name="image.png"/><pic:cNvPicPr/></pic:nvPicPr>
                  <pic:blipFill><a:blip r:embed="rIdImage"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
                  <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="9525" cy="9525"/></a:xfrm>
                  <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>
                </wp:inline></w:drawing></w:r>
              </w:p>
              <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="1800"/></w:tblGrid>
                <w:tr><w:tc><w:tcPr><w:tcW w:w="1800" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>表内原值</w:t></w:r></w:p></w:tc></w:tr>
              </w:tbl><w:sectPr/></w:body></w:document>""",
        }
        with ZipFile(source, "w", ZIP_DEFLATED) as archive:
            for name, contents in parts.items():
                archive.writestr(name, contents)
        paragraphs = ["第一段原文。", "第二段原文。[1]", "表内原值"]
        self.original = "\n".join(paragraphs)
        self.source = {"path": str(source), "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
        self.extract = {**self.file("extract.txt", self.original), "source_sha256": self.source["sha256"]}
        self.state.update(authoritative_manuscript=str(source), source_sha256=self.source["sha256"],
                          sources=[{"path": str(source), "role": "AUTHORITATIVE"}])
        self.state["body_budget"].update(current=revision.count_text(self.original, "characters"), baseline_status="CURRENT",
            baseline={**self.extract, "adoption_status": "USER_ADOPTED"})
        units = []
        start = 0
        for number, paragraph in enumerate(paragraphs, 1):
            units.append({**self.unit, "id": f"part-{number}", "spans": [[start, start + len(paragraph)]]})
            start += len(paragraph) + 1
        self.state["revision"] = {"content_revision": 0, "units": units, "merge_base": {
            **self.extract, "scope": "whole", "unit_spans": {unit["id"]: unit["spans"] for unit in units}}}
        self.save_state()
        self.record.update(source=self.source, extraction=self.extract, unit=units[0],
            artifact=self.file("first-review.txt", "中文原文\n第一段原文。\n修改后中文\n第一段定稿。\n必要说明\n只改正文。"))
        self.file("candidate-record.json", json.dumps(self.record, ensure_ascii=False))
        output = self.root / "final.docx"
        request = {"scope": "whole", "units": ["part-1"], "original_units": ["part-2", "part-3"],
                   "output": str(output)}
        self.file("word-request.json", json.dumps(request, ensure_ascii=False))
        return source, output

    def register_word_paragraph(self):
        response = self.run_cli("decision", "--record", "candidate-record.json",
                                "--intent", "APPROVE_CURRENT", "--author-response", "这段可以")
        self.assertEqual(response.returncode, 0, response.stdout)
        self.accept_proposal(json.loads(response.stdout))

    def register_word_merge(self, *, prompt="", answer="第一段用刚才采纳的，其余照原稿，合成 Word 终稿。"):
        args = ["--author-prompt", prompt] if prompt else []
        response = self.run_cli("decision", "--record", "word-request.json", "--intent", "AUTHORIZE_MERGE",
                                *args, "--author-response", answer)
        self.assertEqual(response.returncode, 0, response.stdout)
        self.accept_proposal(json.loads(response.stdout))

    def test_word_adoption_only_records_the_decision(self):
        source, output = self.word_project()
        original = source.read_bytes()
        files = set(self.root.rglob("*"))
        self.register_word_paragraph()
        state = revision.load_project(self.root)["revision"]
        self.assertEqual([u["status"] for u in state["units"]], ["APPROVED", "PENDING", "PENDING"])
        self.assertEqual(state["units"][0]["author_response"], "这段可以")
        self.assertIsNone(state.get("merge_approval"))
        blocked = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertNotEqual(blocked.returncode, 0)
        self.assertEqual(json.loads(blocked.stdout)["status"], "MERGE_BLOCKED")
        self.assertFalse(output.exists())
        self.assertEqual(files, set(self.root.rglob("*")))
        self.assertEqual(original, source.read_bytes())

    def test_authorized_word_is_a_copy_with_only_adopted_text_updated(self):
        source, output = self.word_project()
        original = source.read_bytes()
        self.register_word_paragraph()
        prompt = "第一段采用已审版本，其余照原稿，现在将全文另存为 final.docx 吗？"
        self.register_word_merge(prompt=prompt, answer="好")
        approval = revision.load_project(self.root)["revision"]["merge_approval"]
        self.assertEqual((approval["author_prompt"], approval["author_response"]), (prompt, "好"))
        self.assertFalse(output.exists())
        response = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        self.assertTrue(Path(json.loads(response.stdout)["output"]).samefile(output))
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with ZipFile(source) as before, ZipFile(output) as after:
            self.assertIsNone(after.testzip())
            self.assertEqual(set(before.namelist()), set(after.namelist()))
            for name in before.namelist():
                if name != "word/document.xml":
                    self.assertEqual(before.read(name), after.read(name), name)
            old_body = ET.fromstring(before.read("word/document.xml")).find(w + "body")
            new_body = ET.fromstring(after.read("word/document.xml")).find(w + "body")
            self.assertEqual("".join(t.text or "" for t in new_body[0].iter(w + "t")), "第一段定稿。")
            self.assertIsNotNone(new_body[0].find(w + "pPr/" + w + "keepNext"))
            self.assertIsNotNone(new_body[0].find(w + "r/" + w + "rPr/" + w + "b"))
            self.assertEqual([ET.tostring(e) for e in list(old_body)[1:]],
                             [ET.tostring(e) for e in list(new_body)[1:]])
            self.assertIsNotNone(new_body[1].find(".//" + w + "drawing"))
            self.assertEqual([field.get(w + "fldCharType") for field in new_body[1].iter(w + "fldChar")],
                             ["begin", "separate", "end"])
            self.assertEqual(new_body[1].find(".//" + w + "instrText").text.strip(), "CITATION Demo2026")
            self.assertEqual([t.text for t in new_body[1].iter(w + "t")], ["第二段原文。", "[1]"])
            self.assertEqual(new_body[2].find(".//" + w + "t").text, "表内原值")
        self.assertEqual(source.read_bytes(), original)
        output.write_bytes(b"previously delivered")
        retry = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertNotEqual(retry.returncode, 0, retry.stdout)
        self.assertEqual(json.loads(retry.stdout)["status"], "MERGE_BLOCKED")
        self.assertEqual(output.read_bytes(), b"previously delivered")

    def test_word_needs_registered_whole_document_scope_and_reply(self):
        source, output = self.word_project()
        self.register_word_paragraph()
        request = json.loads((self.root / "word-request.json").read_text(encoding="utf-8"))
        for record, answer in (
            (request, ""),
            ({**request, "scope": "selected", "original_units": []}, "只交第一段。"),
            ({**request, "output": str(source)}, "合并全文，覆盖原稿。"),
        ):
            with self.subTest(scope=record["scope"], destination=record["output"], answer=answer):
                self.file("other.json", json.dumps(record, ensure_ascii=False))
                result = self.run_cli("decision", "--intent", "AUTHORIZE_MERGE",
                                      "--record", "other.json", "--author-response", answer)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(json.loads(result.stdout)["status"], "MERGE_BLOCKED")
                self.assertIsNone(revision.load_project(self.root)["revision"].get("merge_approval"))
                self.assertFalse(output.exists())

    def test_word_gate_checks_actual_request_and_does_not_reuse_scope_for_a_casual_reply(self):
        _, output = self.word_project()
        self.register_word_paragraph()
        request = json.loads((self.root / "word-request.json").read_text(encoding="utf-8"))
        for answer, prompt in [
            ("这段可以", None), ("继续", None), ("这篇我看完了", None), ("先不要合稿", None),
            ("好", "现在看下一段吗？"), ("先等等", "现在要把全文合成终稿吗？"),
            ("合稿要怎么做？", None), ("等我说合稿再导出 Word。", None),
            ("Don't export a Word document yet.", None), ("先不要合稿，继续改。", None),
            ("好", "先别合稿，好吗？"), ("好", "要合稿，还是继续改下一段？"),
            ("我没让你合稿。", None), ("这句把“合稿”改成“校稿”。", None),
            ("We're discussing how to export the draft.", None),
            ("这段可以，先不合稿。", None), ("全文改好了再合稿。", None),
            ("如果老师同意，合稿吧", None), ("合稿吧，但先别生成 Word", None),
        ]:
            with self.subTest(answer=answer, prompt=prompt):
                self.assertTrue(revision.authorize_merge(self.root, request, answer, prompt)["errors"])
        result = revision.authorize_merge(self.root, request, "麻烦把各段并成一份完整稿。")
        self.assertFalse(result["errors"], result)
        self.assertFalse(revision.authorize_merge(self.root, request, "先别把引言改了，现在合稿。")["errors"])
        for reply, offer in [("yes", "Would you like me to export the revised manuscript as Word?"),
                             ("可以", "你希望现在把全文合成 Word 终稿吗？"), ("合稿吧", "改好了吗？"),
                             ("请把两批合成 Word 终稿，其余照原稿。", None)]:
            with self.subTest(reply=reply, offer=offer):
                self.assertFalse(revision.authorize_merge(self.root, request, reply, offer)["errors"])
        result["proposed_state"]["revision"]["merge_approval"]["author_response"] = "第一段可以"
        self.accept_proposal(result)
        self.assertTrue(revision.merge_confirmed(self.root)["errors"])
        self.assertFalse(output.exists())

    def test_live_word_merge_reads_two_current_revisions_and_excludes_directions(self):
        source, output = self.word_project()
        original_bytes = source.read_bytes()
        units = self.state["revision"]["units"]
        files = []
        for i, (old, tentative) in enumerate([
            ("第一段原文。", "第一段候选。"), ("第二段原文。[1]", "第二段候选。[1]"),
        ]):
            path = self.root / f"batch-{i + 1}.txt"
            path.write_text(f"中文原文\n{old}\n修改后中文\n{tentative}\n必要说明\n说明仅供作者查看。", encoding="utf-8")
            units[i]["candidate_location"] = {"path": path.name, "heading": "修改后中文"}
            files.append(path)
        self.save_state()
        request = {"scope": "whole", "units": ["part-2", "part-1"], "original_units": ["part-3"],
                   "output": str(output)}
        self.assertTrue(revision.merge_confirmed(self.root)["errors"])
        self.assertFalse(output.exists())
        self.file("two-batch-request.json", json.dumps(request))
        consent = self.run_cli("decision", "--intent", "AUTHORIZE_MERGE", "--save",
                               "--record", "two-batch-request.json", "--author-response", "请把各段合成 Word 终稿。")
        self.assertEqual(consent.returncode, 0, consent.stdout)
        self.assertFalse(output.exists())
        # Sidebar saves to the registered files after the scoped request, before export.
        for path in files:
            path.write_text(path.read_text(encoding="utf-8").replace("候选", "作者改定"), encoding="utf-8")
        receipt = revision.merge_confirmed(self.root)
        self.assertFalse(receipt["errors"], receipt)
        with ZipFile(source) as before, ZipFile(output) as after:
            xml = before.read("word/document.xml").decode().replace(">原文。<", ">作者改定。<").replace(
                ">第二段原文。<", ">第二段作者改定。<")
            self.assertEqual(after.read("word/document.xml").decode(), xml)
            self.assertEqual(before.namelist(), after.namelist())
            for name in before.namelist():
                if name != "word/document.xml":
                    self.assertEqual(after.read(name), before.read(name))
        self.assertEqual(source.read_bytes(), original_bytes)

    def test_live_word_merge_keeps_author_citation_edits_even_when_notes_retain_old_sources(self):
        source, output = self.word_project()
        body = "第一段报告了正确率（甲，2024）和反应时（乙，2025）。"
        note = {"issue_id": "measures", "question": "研究报告了哪些指标？", "manuscript_location": "第一段",
                "action": "reuse", "search_note": "核对随稿研究", "counterevidence": "未见",
                "coverage_limit": "只涉及测量指标", "stop_reason": "已查到结果表", "evidence_status": "ALIGNED",
                "conclusion": "两篇分别报告不同指标，建议逐项标出依据。",
                "revised_span": body, "sources": [], "citation_use": []}
        notes = [note["conclusion"]]
        for sid, claim, cite, quote in [("a", "正确率", "（甲，2024）", "正确率为 90%"),
                                         ("b", "反应时", "（乙，2025）", "反应时为 500 ms")]:
            note["sources"].append({"source_id": sid, "reference": cite, "access_level": "excerpt",
                                    "locator": "表1", "observed_support": quote, "relation": "supports",
                                    "applicability": claim})
            note["citation_use"].append({"source_id": sid, "claim": claim, "citation": cite})
            notes.append(f"{cite} 表1 {quote}")
        display = f"中文原文\n第一段原文。\n修改后中文\n{body}\n必要说明\n" + "\n".join(notes)
        self.record.pop("artifact")
        self.record.update(display_text=display, evidence_issues=["measures"], evidence_review=[note])
        receipt = revision.save_candidate(self.root, self.record)
        path = self.root / receipt["path"]
        self.assertEqual(receipt["display_text"], display)
        self.assertEqual(path.read_bytes(), display.encode("utf-8"))
        self.register_word_merge(answer="按修改稿合成 Word，其余照原稿。")
        # A sidebar edit removes one finding and changes the other citation, leaving the notes intact.
        final = "第一段只报告反应时（丙，2026）。"
        path.write_text(display.replace(body, final), encoding="utf-8")
        self.assertFalse(revision.merge_confirmed(self.root)["errors"])
        with ZipFile(source) as before, ZipFile(output) as after:
            expected = before.read("word/document.xml").decode().replace(">原文。<", ">只报告反应时（丙，2026）。<")
            self.assertEqual(after.read("word/document.xml").decode(), expected)

    def test_live_word_merge_preserves_word_paragraph_breaks_in_one_batch(self):
        source, output = self.word_project()
        flow = self.state["revision"]
        first, second, table = flow["units"]
        spans = first["spans"] + second["spans"]
        first["spans"] = spans
        first["candidate_location"] = {"path": "two-paragraphs.txt", "heading": "修改后中文"}
        flow["units"] = [first, table]
        flow["merge_base"]["unit_spans"][first["id"]] = spans
        original = "第一段原文。\n\n第二段原文。[1]"
        new = original.replace("原文", "作者改定")
        self.file("two-paragraphs.txt", f"中文原文\n{original}\n修改后中文\n{new}\n必要说明\n修改前两段。")
        self.save_state()
        request = {"scope": "whole", "units": [first["id"]], "original_units": [table["id"]], "output": str(output)}
        self.accept_proposal(revision.authorize_merge(self.root, request, "按两段最新文字合稿。"))
        receipt = revision.merge_confirmed(self.root)
        self.assertFalse(receipt["errors"], receipt)
        with ZipFile(source) as before, ZipFile(output) as after:
            expected = before.read("word/document.xml").decode().replace("原文", "作者改定")
            self.assertEqual(after.read("word/document.xml").decode(), expected)

    def test_live_batch_obeys_explicit_rejection_retention_and_later_acceptance(self):
        source, output = self.word_project()
        unit = self.state["revision"]["units"][0]
        unit["candidate_location"] = {"path": "first-review.txt", "heading": "修改后中文"}
        self.file("first-review.txt", "中文原文\n第一段原文。\n修改后中文\n我的修改。\n必要说明\n说明。")
        request = json.loads((self.root / "word-request.json").read_text(encoding="utf-8"))
        for intent in ("REJECT", "PARTIAL", "DEFER"):
            unit.update(status="PENDING", last_review={"intent": intent, "author_response": "先放着"})
            self.save_state()
            self.assertTrue(revision.authorize_merge(self.root, request, "合稿吧")["errors"])
        unit.pop("last_review")
        unit.update(status="APPROVED", author_response="这段可以")
        self.save_state()
        view, _, _ = revision._merge_view(self.root, self.state, request)
        self.assertEqual(view["units"][0]["choice"], "LIVE")
        unit["status"] = "RETAINED"
        self.save_state()
        self.register_word_merge(answer="请合稿。")
        self.assertFalse(revision.merge_confirmed(self.root)["errors"])
        with ZipFile(source) as before, ZipFile(output) as after:
            self.assertEqual(before.read("word/document.xml"), after.read("word/document.xml"))

    def test_live_word_merge_refuses_missing_or_misbound_revised_section(self):
        _, output = self.word_project()
        unit = self.state["revision"]["units"][0]
        path = self.root / "first-review.txt"
        unit["candidate_location"] = {"path": path.name, "heading": "修改后中文"}
        self.save_state()
        self.register_word_merge()
        good = path.read_text(encoding="utf-8")
        for broken in (good.replace("修改后中文", "必要说明"), good.replace("第一段原文。", "另一段原文。"), None):
            if broken is None:
                path.unlink()
            else:
                path.write_text(broken, encoding="utf-8")
            self.assertTrue(revision.merge_confirmed(self.root)["errors"])
            self.assertFalse(output.exists())

    def test_word_export_rechecks_current_decisions_and_source(self):
        source, output = self.word_project()
        self.register_word_paragraph()
        self.register_word_merge()
        for path in (Path(self.record["artifact"]["path"]), source):
            with self.subTest(stale=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b" changed")
                    result = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertEqual(json.loads(result.stdout)["status"], "MERGE_BLOCKED")
                    self.assertFalse(output.exists())
                finally:
                    path.write_bytes(original)

    def test_word_separate_extraction_rejects_a_span_pointing_to_a_different_passage(self):
        source, output = self.word_project()
        original = source.read_bytes()
        local = "表内原值"
        local_extract = {**self.file("table-only.txt", local), "source_sha256": self.source["sha256"]}
        self.assertNotEqual(local_extract["sha256"], self.extract["sha256"])
        layout = self.state["revision"]["merge_base"]["unit_spans"]
        layout["part-1"], layout["part-3"] = layout["part-3"], layout["part-1"]
        unit = self.state["revision"]["units"][2]
        unit.update(spans=[[0, len(local)]], counted_in_budget=False)
        self.save_state()
        self.record["evidence_review"][0]["sources"][0]["observed_support"] = local
        self.record.update(unit=unit, extraction=local_extract,
            artifact=self.file("table-review.txt", f"中文原文\n{local}\n修改后中文\n第一段定稿。\n必要说明\n表内标明定稿范围。"))
        self.file("candidate-record.json", json.dumps(self.record, ensure_ascii=False))
        self.file("word-request.json", json.dumps({
            "scope": "whole", "units": ["part-3"], "original_units": ["part-1", "part-2"], "output": str(output)}))
        self.register_word_paragraph()
        response = self.run_cli("decision", "--record", "word-request.json", "--intent", "AUTHORIZE_MERGE",
                                "--author-response", "表内用刚确认的版本，其余照原稿，合成 Word。")
        if response.returncode == 0:
            self.accept_proposal(json.loads(response.stdout))
            response = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertNotEqual(response.returncode, 0, response.stdout)
        self.assertEqual(json.loads(response.stdout)["status"], "MERGE_BLOCKED")
        self.assertFalse(output.exists())
        self.assertEqual(source.read_bytes(), original)

    def test_word_export_refuses_stale_text_mapping_and_field_result_replacement(self):
        for field_edit in (False, True):
            with self.subTest(field_edit=field_edit):
                source, output = self.word_project(document_tail="原文。" if field_edit else "不同。")
                original = source.read_bytes()
                if field_edit:
                    self.record.update(unit=self.state["revision"]["units"][1],
                        artifact=self.file("field-review.txt", "中文原文\n第二段原文。[1]\n修改后中文\n第二段原文。[2]\n必要说明\n试改域结果。"))
                    self.file("candidate-record.json", json.dumps(self.record, ensure_ascii=False))
                    self.file("word-request.json", json.dumps({
                        "scope": "whole", "units": ["part-2"], "original_units": ["part-1", "part-3"],
                        "output": str(output)}))
                self.register_word_paragraph()
                response = self.run_cli("decision", "--record", "word-request.json", "--intent", "AUTHORIZE_MERGE",
                                        "--author-response", "采用确认的段落，其他照原稿，合成 Word。")
                if response.returncode == 0:
                    self.accept_proposal(json.loads(response.stdout))
                    response = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
                self.assertNotEqual(response.returncode, 0, response.stdout)
                self.assertEqual(json.loads(response.stdout)["status"], "MERGE_BLOCKED")
                self.assertFalse(output.exists())
                self.assertEqual(source.read_bytes(), original)

    def test_decision_cli_publishes_only_to_a_new_authorized_txt(self):
        first, _ = self.two_paragraph_decisions()
        self.accept_proposal(revision.propose_decision(
            self.root, first["record"], first["intent"], "第一段用修改稿。"))
        source = Path(self.source["path"])
        source_bytes = source.read_bytes()
        target = self.root / "confirmed.txt"
        request = {"scope": "selected", "units": ["body-1"], "output": str(target)}
        self.file("merge-request.json", json.dumps(request, ensure_ascii=False))
        authorization = self.run_cli("decision", "--intent", "AUTHORIZE_MERGE", "--record",
            "merge-request.json", "--author-response", "只合并第一段，另存为 confirmed.txt。")
        self.assertEqual(authorization.returncode, 0, authorization.stdout + authorization.stderr)
        self.assertFalse(target.exists())
        self.accept_proposal(json.loads(authorization.stdout))

        published = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertEqual(published.returncode, 0, published.stdout + published.stderr)
        self.assertTrue(Path(json.loads(published.stdout)["output"]).samefile(target))
        self.assertEqual(target.read_bytes(), "第一段定稿。".encode("utf-8"))

        target.write_bytes(b"existing author edits")
        retry = self.run_cli("decision", "--intent", "MERGE_CONFIRMED")
        self.assertNotEqual(retry.returncode, 0)
        self.assertTrue(json.loads(retry.stdout)["errors"])
        self.assertEqual(target.read_bytes(), b"existing author edits")
        self.assertEqual(source.read_bytes(), source_bytes)

    def test_stage_cli_retains_explicit_author_order_without_reapproval(self):
        result = self.run_cli("stage", "--section", "abstract", "--explicit-stage-request", "本次先给我摘要候选")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["author_stage_request"], "本次先给我摘要候选")

    def test_cli_candidate_and_decision_are_read_only(self):
        self.file("record.json", json.dumps(self.record, ensure_ascii=False))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for command, args in [("candidate", []), ("decision", ["--intent", "APPROVE_CURRENT", "--author-response", "就用这一版吧"] )]:
            result = self.run_cli(command, "--record", "record.json", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["read_only"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_sync_cannot_call_a_missing_or_changed_english_file_current(self):
        record = {"authorized": True, "unit_id": "body-1", "chinese": self.extract,
                  "english_based_on_sha256": self.extract["sha256"], "chinese_status": "APPROVED"}
        self.assertNotEqual(revision.sync_status(record, self.root)["status"], "CURRENT")
        record["english"] = self.file("english.txt", "first")
        Path(record["english"]["path"]).write_text("changed", encoding="utf-8")
        self.assertEqual(revision.sync_status(record, self.root)["status"], "UNRESOLVED")

    def test_malformed_records_return_bounded_errors(self):
        self.record["unit"] = []
        self.assertTrue(revision.validate_candidate(self.record, self.root))
        self.state["revision"] = None
        self.save_state()
        result = self.run_cli("preflight")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(json.loads(result.stdout)["errors"])
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
