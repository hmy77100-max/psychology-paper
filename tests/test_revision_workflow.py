"""Executable synthetic revision journeys; never open real manuscripts."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import subprocess
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import revision_check as revision
from project_state import render_json_frontmatter


class RevisionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.original = "第一段原文。\n第二段原文。"
        self.source = self.file("paper.txt", self.original)
        self.extract = self.file("extract.txt", self.original)
        self.artifact = self.file("candidate.txt", "中文原文\n" + self.original +
                                  "\n修改后中文\n合并后的候选。\n必要说明\n合并两个排版段，保留论点。")
        self.unit = {"id": "body-1", "section": "introduction", "function": "motivate question",
                     "closure": "complete rationale", "spans": [[0, len(self.original)]], "status": "PENDING"}
        self.record = {"mode": "chinese", "source": self.source,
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
