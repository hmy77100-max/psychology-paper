import copy
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from test_resource_loader import RESOURCE_BUDGET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def module(name):
    path = ROOT / 'scripts' / (name + '.py')
    if not path.is_file():
        raise AssertionError(f'Missing review support: {path.name}')
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def evidence_note():
    return {
        'issue_id': 'REVIEW-01',
        'question': 'Does the adapted measure support the construct label?',
        'manuscript_location': 'Methods 2.1; Appendix B',
        'search_note': 'Compared original and adapted versions supplied by author.',
        'sources': [{
            'source_id': 'SOURCE-01',
            'reference': 'https://example.org/original-measure',
            'access_level': 'full_text',
            'locator': 'Methods, Measures, paragraph 2',
            'observed_support': 'The original defines occupational recovery.',
            'applicability': 'Different adaptation; transfer remains uncertain.',
            'relation': 'qualifies',
        }],
        'counterevidence': 'No comparable validation of this adaptation located.',
        'evidence_status': 'UNRESOLVED',
        'conclusion': 'Confirm the actual adaptation before recommending a name.',
        'coverage_limit': 'Adapted version validation unavailable.',
        'stop_reason': 'Available sources do not resolve adaptation validity.',
    }


class ReviewEvidenceTests(unittest.TestCase):
    def reading_case(self):
        note = dict(evidence_note(), action="read", evidence_status="BOUNDED",
                    revised_span="该版本有待检验。", citation_use=[],
                    search={"source": "web", "query": "adaptation", "status": "candidates",
                            "hits": ["doi:10.1234/TEST", "https://doi.org/10.1234/test", "10.1234/new"]})
        note["sources"][0].update(reference="10.1234/test")
        other = dict(note["sources"][0], source_id="s2", reference="10.1234/new",
                     observed_support="A different scale was used.", relation="context")
        record = {"source_text": "这份量表适用。", "evidence_review": [note], "evidence_issues": [note["issue_id"]],
                  "display_text": "中文原文\n这份量表适用。\n修改后中文\n该版本有待检验。\n必要说明\n"
                                  + " ".join((note["conclusion"], "10.1234/test", "10.1234/new",
                                    other["locator"], other["observed_support"], note["sources"][0]["observed_support"]))}
        return record, note, other

    def test_managed_opens_return_to_model_and_do_not_force_citation(self):
        import review_evidence as review, revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="worker-one"):
            root = Path(tmp)
            key = review.bind_passage(root, record["source_text"])
            receipt = dict(passage_key=key, opened=["pmid:16442088", "pmid:16442088", "10.1234/test"],
                           partial=True, search_rows=90, uncertain=1, unavailable=1)
            os.environ["PP_HOST_REVIEW"] = json.dumps(receipt)
            with self.assertRaises(revision.EvidenceRequired) as caught:
                revision.save_candidate(root, record)
            result = caught.exception.result()
            self.assertEqual(result["host_review"]["missing"], ["pmid:16442088"])
            self.assertEqual(result["retrieval_scope"]["host_coverage"], "partial")
            self.assertIn("16442088", " ".join(result["errors"]))
            self.assertFalse(list(root.glob("*.txt")))
            with patch.dict(os.environ, CODEX_THREAD_ID="different"):
                self.assertFalse(revision.validate_candidate(record, root))
            source = dict(other, source_id="s3", reference="https://pubmed.ncbi.nlm.nih.gov/16442088/",
                          applicability="Different task; exclude from this claim.")
            note["sources"].append(source)
            record["display_text"] += "\n" + source["reference"]
            self.assertTrue(revision.validate_candidate(record, root))
            record["display_text"] += " " + source["applicability"]
            with patch.dict(source, paper_id="pmid:999"):
                self.assertTrue(revision.validate_candidate(record, root))
            saved = revision.save_candidate(root, record)
            self.assertEqual(saved["host_review"]["missing"], [])
            self.assertEqual(saved["host_review"]["matched"], 2)
            self.assertEqual(saved["host_review"]["unavailable"], 1)
            self.assertEqual(note["citation_use"], [])

    def test_managed_search_only_unknown_or_bad_input_never_implies_full_coverage(self):
        import review_evidence as review, revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="worker-two"):
            root = Path(tmp)
            key = review.bind_passage(root, record["source_text"])
            for bad in ("{", "[]", json.dumps({"passage_key":key,"opened":[{}]})):
                with patch.dict(os.environ, PP_HOST_REVIEW=bad):
                    self.assertTrue(revision.validate_candidate(record, root))
            os.environ["PP_HOST_REVIEW"] = json.dumps(dict(passage_key=key, opened=[], partial=False,
                                                          search_rows=45, uncertain=2, unavailable=1))
            result = revision.save_candidate(root, record)
            self.assertEqual(result["host_review"]["missing"], [])
            self.assertEqual(result["retrieval_scope"]["host_coverage"], "observed_opens")

    def test_public_response_returns_to_local_user_without_sharing_the_scope_store(self):
        import review_evidence as review
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="offline"):
            key = review.bind_passage(tmp, "只留在本机的草稿")
            args = [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/review_evidence.py"),
                    "--register-lookup", key, "--issue", "q2"]
            def submit(data, session="offline"):
                return subprocess.run(args, input=json.dumps(data), cwd=tmp, encoding="utf8", capture_output=True,
                                      env=dict(os.environ, CODEX_THREAD_ID=session, TEMP=tmp, TMP=tmp, TMPDIR=tmp))
            data = dict(origin="external_lookup", status="partial", source="PubMed", reading_status="not_checked",
                        records=[{"pmid":"123"}, {"pmid":"123"}], missing_pmids=["124"], returned=2)
            for bad in ([], dict(data, returned=3), dict(data, status="not_found"),
                        dict(data, records=["test"], returned=1), dict(data, origin="author")):
                self.assertNotEqual(submit(bad).returncode, 0)
            self.assertNotEqual(submit(data, "other").returncode, 0)
            self.assertFalse(review.passage_papers(tmp, "只留在本机的草稿")[1])
            run = submit(data)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(run.stdout)
            self.assertEqual((result["paper_ids"], result["lookup_status"]), (["pmid:123"], "partial"))
            self.assertIn("124", result["missing_pmids"])
            self.assertEqual(len(review.passage_papers(tmp, "只留在本机的草稿")[1]), 2)
            self.assertNotIn(key, run.stdout)

    def test_binding_uses_no_network_or_manuscript_store_and_expires(self):
        import review_evidence as review, load_skill_resources as loader
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="test-first"):
            root = Path(tmp)
            passage = "作者未发表的研究段落，不应出现在数据库。"
            key = review.bind_passage(root, passage)
            self.assertEqual(review.passage_papers(root, passage_key=key), (key, set()))
            self.assertNotIn(passage.encode(), loader._scope_store(root)[1].read_bytes())
            with patch.dict(os.environ, CODEX_THREAD_ID="test-second"), self.assertRaises(ValueError):
                review.passage_papers(root, passage_key=key, register=["10.1234/other"])
            with self.assertRaises(ValueError):
                review.passage_papers(root / "another", passage_key=key)
            with self.assertRaises(ValueError):
                review.passage_papers(root, "other", passage_key=key)
            with self.assertRaises(ValueError):
                review.bind_passage(root, "  ")
            with patch.object(review.time, "time", return_value=review.time.time()+90000), self.assertRaises(ValueError):
                review.passage_papers(root, passage_key=key)

    def test_local_bind_cli_returns_key_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = [sys.executable, "-X", "utf8", str(ROOT / "scripts/review_evidence.py"), "--bind-passage"]
            result = subprocess.run(cmd, input="未发表的引言", cwd=tmp, text=True, capture_output=True,
                                    encoding="utf8", env=dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("未发表", result.stdout)
            self.assertRegex(json.loads(result.stdout)["passage_key"], r"^[0-9a-f]{64}$")

    def test_citation_diff_compares_body_markers_not_years_or_theory_in_notes(self):
        from review_evidence import citation_changes
        source = ("Wang 和 Simons（1999）发现。Huff等人（2010）指出。"
                  "资源有限（Cavanagh & Alvarez, 2005; 王明等，2019a，2019b）。"
                  "Thomas 和 Seiffert（2010，2011）报告。")
        body = ("Huff et al. (2010) report. 结果（Wang & Simons, 1999；王明等，2019b）。"
                "Thomas and Seiffert (2011) found. Howe和Holcombe（2012）认为。")
        diff = citation_changes(source, body)
        self.assertEqual((len(diff["retained"]), len(diff["added"]), len(diff["removed"])), (4, 1, 3))
        self.assertIn("Thomas & Seiffert 2010", diff["removed"])
        self.assertIn("Howe & Holcombe 2012", diff["added"])
        for s in ("2020年入组，统计至（2023）。[1] F(1, 2020) = 2.", "样本（N，2023）", "第1组（2021）"):
            self.assertEqual(citation_changes("", s)["added"], [])

    def test_removed_citations_need_a_visible_disposition_even_when_named_in_notes(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        old = "任务依赖有限资源（Cavanagh & Alvarez, 2005）。"
        record["display_text"] = record["display_text"].replace(record["source_text"], old) + " Cavanagh和Alvarez（2005）"
        record["source_text"] = old
        key = "Cavanagh & Alvarez 2005"
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(revision.EvidenceRequired, "removed_citations"):
                revision.save_candidate(tmp, record)
            self.assertFalse(list(Path(tmp).glob("*.txt")))
            note["removed_citations"] = {key: "dropped"}
            with patch.dict(record, display_text=record["display_text"].replace("该版本有待检验。", "任务依赖有限资源。")), \
                    patch.dict(note, revised_span="任务依赖有限资源。"):
                self.assertIn("unchanged", str(revision.validate_candidate(record, tmp)))
            for invalid in ("replaced", "open", "yes"):
                with patch.dict(note, removed_citations={key: invalid}):
                    self.assertTrue(revision.validate_candidate(record, tmp))
            note["conclusion"] = "删去资源理论这一论断，故撤下相应引文。"
            self.assertTrue(revision.validate_candidate(record, tmp))
            record["display_text"] += note["conclusion"]
            saved = revision.save_candidate(tmp, record)
            self.assertEqual(saved["citation_changes"]["removed"], [key])
            self.assertEqual(saved["retrieval_scope"]["declared_hits"], 2)
            self.assertEqual(saved["retrieval_scope"]["pp_registered"], 0)

    def test_replacement_and_open_question_are_distinct_from_dropping_a_claim(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        key = "Wang & Lee 2000"
        old = "该量表适用于本地样本（Wang & Lee, 2000）。"
        body = "本地样本支持该量表（Chen, 2020）。"
        record["display_text"] = record["display_text"].replace(record["source_text"], old).replace(
            note["revised_span"], body)
        record["source_text"] = old
        note.update(removed_citations={key: "replaced"}, revised_span=body,
                    citation_use=[dict(source_id="SOURCE-01", citation="Chen, 2020")])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("notes", str(revision.validate_candidate(record, tmp)))
            record["display_text"] += " Wang 和 Lee（2000）未覆盖本地样本，改引本地验证。"
            self.assertFalse(revision.validate_candidate(record, tmp))
            note.update(removed_citations={key: "open"}, evidence_status="UNRESOLVED")
            self.assertTrue(revision.validate_candidate(record, tmp))
            record["display_text"] += note["coverage_limit"]
            self.assertFalse(revision.validate_candidate(record, tmp))

    def test_prose_prefix_and_dates_are_not_authors(self):
        from review_evidence import citation_changes
        self.assertEqual(citation_changes("根据王明等人（2019）的发现。", "发现（王明等，2019）。")["removed"], [])
        self.assertEqual(citation_changes("", "使用软件 SPSS（2020）。研究时期（2018）及以后。")["added"], [])

    def test_enumerated_authors_keep_the_full_list_in_both_citation_forms(self):
        from review_evidence import citation_changes
        old = "Chen、Wu等（2019）与Wu等（2019）报告。Chen、Wu等人（2019）还指出。"
        new = "结果一致（Chen、Wu等，2019；Wu et al., 2019）。"
        self.assertEqual(citation_changes(old, new), {
            "retained": ["Chen & Wu et al. 2019", "Wu et al. 2019"],
            "added": [], "removed": [], "fewer_mentions": {"Chen & Wu et al. 2019": [2, 1]}})
        diff = citation_changes(new, "结果一致（Chen、Li等，2019；Wu等，2019）。")
        self.assertEqual(diff["removed"], ["Chen & Wu et al. 2019"])
        self.assertEqual(diff["added"], ["Chen & Li et al. 2019"])
        self.assertEqual(citation_changes("张明、李华、陈平等（2021）报告。",
                                          "结论（张明、李华与陈平等，2021）。")["retained"],
                         ["张明 & 李华 & 陈平 et al. 2021"])

    def test_name_particles_keep_surnames_in_groups_and_standalone_fragments(self):
        from review_evidence import citation_changes
        old = "结果（Wood, 2018; di Marco & García, 2019；van der Meer等，2020a，2020b）。"
        new = "Wood (2018) reported. di Marco和García（2019）与van der Meer等（2020a）也发现。"
        self.assertEqual(citation_changes(old, new), {
            "retained": ["Wood 2018", "di Marco & García 2019", "van der Meer et al. 2020a"],
            "added": [], "removed": ["van der Meer et al. 2020b"]})
        self.assertEqual(citation_changes("", "López & de la Cruz, 2015")["added"],
                         ["López & de la Cruz 2015"])
        self.assertEqual(citation_changes("（如van den Berg, 2017）", "Berg（2017）")["removed"],
                         ["van den Berg 2017"])
        self.assertEqual(citation_changes("", "Reported by Smith (2015). (the sample, 2020)")["added"],
                         ["Smith 2015"])

    def test_enumeration_does_not_capture_prose_before_names_or_years(self):
        from review_evidence import citation_changes
        self.assertEqual(citation_changes("根据陈刚、孙明等（2010）提出的解释。",
                                          "结果（陈刚、孙明等，2010）。")["retained"],
                         ["陈刚 & 孙明 et al. 2010"])
        self.assertEqual(citation_changes("", "第一、Martin等（2021）指出。")["added"],
                         ["Martin et al. 2021"])
        self.assertEqual(citation_changes("", "分组、测量（2020）及数据（均值、标准差，2020）。")["added"], [])
        self.assertEqual(citation_changes("孙明等（2010）与陈刚、周敏等（2011）分别报告。",
                                          "发现（孙明等，2010；陈刚、周敏等，2011）。")["retained"],
                         ["孙明 et al. 2010", "陈刚 & 周敏 et al. 2011"])

    def test_multiauthor_reformatting_preserves_checks_for_real_omissions(self):
        from review_evidence import _change_errors
        before = "Ortiz、de Sousa等（2018）发现。实验验证了该差异（Ruiz & von Braun, 2020）。"
        after = "实验验证了该差异（Ortiz、de Sousa等，2018；Ruiz & von Braun, 2020）。"
        report = {}
        self.assertEqual(_change_errors([], before, after, "", report), [])
        self.assertEqual(report["citation_changes"]["retained"],
                         ["Ortiz & de Sousa et al. 2018", "Ruiz & von Braun 2020"])
        missing = after.replace("；Ruiz & von Braun, 2020", "")
        self.assertIn("Missing from revised body: Ruiz & von Braun 2020",
                      str(_change_errors([], before, missing, "", {})))

    def test_new_body_source_cannot_hide_in_notes_or_unrelated_citation_use(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        body = "Huff等人（2010）报告了场景更新。另有发现（Howe & Holcombe, 2012）。"
        record["display_text"] = record["display_text"].replace(note["revised_span"], body)
        note.update(revised_span=body, citation_use=[dict(source_id="SOURCE-01", claim="场景更新", citation="Huff等人（2010）")])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(revision.EvidenceRequired, "Howe & Holcombe 2012"):
                revision.save_candidate(tmp, record)
            self.assertFalse(list(Path(tmp).glob("*.txt")))

    def test_grouped_citations_need_separate_sources_and_cannot_hide_verbatim_text(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        other.update(relation="supports")
        note["sources"].append(other)
        claim = "目标数量增加时追踪绩效下降"
        group = "（Huff et al., 2010；Wang et al., 2012）"
        body = claim + group + "。"
        record["display_text"] = record["display_text"].replace(note["revised_span"], body)
        use = dict(source_id="SOURCE-01", citation=group, claim=claim)
        note.update(revised_span=body, citation_use=[use])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("citation_use", str(revision.validate_candidate(record, tmp)))
            note["citation_use"].append(dict(use, source_id="s2"))
            self.assertFalse(revision.validate_candidate(record, tmp))
            record["display_text"] = record["display_text"].replace(body, claim + "。").replace(
                record["source_text"], body) + group
            record["source_text"] = body
            note.update(revised_span=claim + "。", citation_use=[],
                        removed_citations={"Huff et al. 2010": "dropped", "Wang et al. 2012": "dropped"})
            self.assertIn("unchanged", str(revision.validate_candidate(record, tmp)))

    def test_repeated_citation_counts_are_advisory_and_examples_are_not_authors(self):
        from review_evidence import citation_changes
        old = "One (e.g., Smith, 2020). Another (Smith, 2020)."
        diff = citation_changes(old, "Both findings (Smith, 2020).")
        self.assertEqual(diff["removed"], [])
        self.assertEqual(diff["fewer_mentions"], {"Smith 2020": [2, 1]})
        self.assertEqual(citation_changes("证据（如Pylyshyn & Storm, 1988）。", "")["removed"],
                         ["Pylyshyn & Storm 1988"])

    def test_body_citations_require_a_local_claim_and_an_inspected_source(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        body = "该量表反映恢复。另有研究考察工作满意度（甲，2020）。"
        note["revised_span"] = body
        record["display_text"] = record["display_text"].replace("该版本有待检验。", body)
        record["display_text"] += " （甲，2020） （乙，2019）"
        use = dict(source_id="SOURCE-01", claim="该量表反映恢复", citation="（甲，2020）")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(revision.EvidenceRequired, "citation_use"):
                note.pop("citation_use")
                revision.save_candidate(tmp, record)
            for bad in (None, {}, [None], [use], [dict(use, citation="（乙，2019）")],
                        [dict(use, claim="未出现的文字")], [dict(use, claim="")],
                        [dict(use, claim=use["citation"])], [dict(use, citation="")],
                        [dict(use, source_id="not-reviewed", claim="工作满意度")],
                        [dict(source_id="SOURCE-01", citation=use["citation"])]):
                with self.subTest(bad=bad), patch.dict(note, citation_use=bad):
                    with self.assertRaisesRegex(revision.EvidenceRequired, "citation_use"):
                        revision.save_candidate(tmp, record)
            self.assertFalse(list(Path(tmp).glob("*.txt")))
            note["citation_use"] = [dict(use, claim="工作满意度")]
            with patch.dict(note, revised_span="该量表反映恢复。"):
                self.assertIn("citation_use", str(revision.validate_candidate(record, tmp)))
            for change in ({"access_level": "snippet"}, {"relation": "unresolved"}):
                with patch.dict(note["sources"][0], change):
                    self.assertIn("citation_use", str(revision.validate_candidate(record, tmp)))
            self.assertEqual(revision.save_candidate(tmp, record)["display_text"], record["display_text"])

    def test_citation_locations_allow_reuse_groups_and_notes_only(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note.pop("search")
        other.update(relation="challenges")
        note.update(action="reuse", sources=[*note["sources"], other])
        uses = [dict(source_id=sid, claim="抑郁症状预测后续自尊", citation=ref)
                for sid, ref in (("SOURCE-01", "甲，2020"), ("s2", "乙，2019"))]
        cases = [
            ("抑郁症状预测后续自尊（甲，2020；乙，2019）。", uses, True),
            ("甲等（2020）报告了个体差异。抑郁症状预测后续自尊[2]。",
             [dict(uses[0], claim="个体差异", citation="甲等（2020）"), dict(uses[0], citation="[2]")], True),
            ("Gittins et al. (2020) found a lagged effect.",
             [dict(source_id="SOURCE-01", citation="Gittins et al. (2020)")], True),
            ("A lagged effect was found. Smith et al. (2020) measured recall.",
             [dict(uses[0], claim="lagged effect", citation="Smith et al. (2020)")], False),
            ("（甲，2020）。", [dict(source_id="SOURCE-01", citation="（甲，2020）")], False),
            ("该量表反映恢复（甲，2020）。", [dict(source_id="SOURCE-01", citation="（甲，2020）")], True),
            ("抑郁症状预测后续自尊。另有发现（甲，2020）。",
             [dict(uses[0], citation="（甲，2020）")], False),
            ("原有表述不加引文。", [], True),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for body, links, valid in cases:
                with self.subTest(body=body), patch.dict(note, revised_span=body, citation_use=links):
                    updated = dict(record, display_text=record["display_text"].replace("该版本有待检验。", body))
                    errors = revision.validate_candidate(updated, tmp)
                    self.assertEqual(not errors, valid, errors)

    def test_citation_check_cannot_stand_in_for_a_separate_inference(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            single = dict(record)
            single.pop("evidence_issues")
            with self.assertRaisesRegex(revision.EvidenceRequired, "evidence_issues"):
                revision.save_candidate(root, single)
            record["evidence_issues"].append("transfer")
            with self.assertRaisesRegex(revision.EvidenceRequired, "transfer"):
                revision.save_candidate(root, record)
            copied = copy.deepcopy(note)
            copied.update(question="Why generalize to a new population?", issue_id="transfer")
            copied["sources"][0].update(source_id="other", reference="https://doi.org/10.1234/TEST")
            copied["sources"].reverse()
            record["evidence_review"].append(copied)
            record["display_text"] += " https://doi.org/10.1234/TEST"
            with self.assertRaisesRegex(revision.EvidenceRequired, "same evidence"):
                revision.save_candidate(root, record)
            # One paper can legitimately answer both questions.
            copied.update(action="reuse", conclusion="样本仅限在职人员，保留跨人群适用性问题。")
            copied.pop("search")
            record["display_text"] += copied["conclusion"]
            with patch.dict(copied, revised_span="只在说明里出现。"):
                self.assertIn("revised_span", str(revision.validate_candidate(record, root)))
            self.assertFalse(list(root.glob("*.txt")))
            saved = revision.save_candidate(root, record)
            self.assertEqual(saved["reading_coverage"]["inspected"], 2)

    def test_empty_scoped_search_still_has_a_question_and_allows_an_honest_limit(self):
        import io
        from contextlib import redirect_stdout
        import literature_query as query, revision_check as revision, load_skill_resources as loader
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="test-pp-inference"):
            root = Path(tmp) / "work"
            root.mkdir()
            issue = "transfer-local"
            with patch.object(query, "query_crossref", return_value={"status": "not_found"}) as call, \
                    redirect_stdout(io.StringIO()), patch.object(sys, "stdin", io.StringIO(record["source_text"])):
                self.assertEqual(query.main(["--query", "transfer", "--for-passage", "--issue", issue,
                                             "--project-root", str(root)]), 0)
            self.assertNotIn(issue, str(call.call_args))
            self.assertNotIn(issue.encode(), loader._scope_store(root)[1].read_bytes())
            with self.assertRaisesRegex(revision.EvidenceRequired, "issue"):
                revision.save_candidate(root, record)
            with patch.dict(os.environ, CODEX_THREAD_ID="another"):
                self.assertFalse(revision.validate_candidate(record, root))
            record["evidence_issues"].append(issue)
            unresolved = dict(evidence_note(), issue_id=issue, action="search", sources=[],
                              search={"source": "Crossref", "query": "transfer", "status": "not_found"},
                              revised_span=note["revised_span"], conclusion="未找到适用性研究，保留为问题。")
            record["evidence_review"].append(unresolved)
            record["display_text"] += unresolved["coverage_limit"] + unresolved["conclusion"]
            self.assertEqual(revision.save_candidate(root, record)["status"], "CANDIDATE_SAVED")

    def test_missing_paper_snippet_and_off_target_rewrite_block_txt(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(revision.EvidenceRequired, "10.1234/new"):
                revision.save_candidate(root, record)
            note["sources"].append(other)
            for field, bad in (("access_level", "snippet"), ("observed_support", ""), ("locator", "")):
                with self.subTest(field=field), patch.dict(other, {field: bad}):
                    self.assertTrue(revision.validate_candidate(record, root))
            for span in ("", "改文没有这句话。", note["conclusion"]):
                with patch.dict(note, revised_span=span):
                    self.assertTrue(revision.validate_candidate(record, root))
            self.assertFalse(list(root.glob("*.txt")))
            result = revision.save_candidate(root, record)
            self.assertEqual(result["reading_coverage"], {"inspected": 2, "abstract_only": 0, "unavailable": 0})
            self.assertEqual((root / result["path"]).read_text(encoding="utf8"), record["display_text"])

    def test_context_abstract_and_inaccessible_are_not_silently_counted_as_body_reads(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            other.update(access_level="abstract")
            self.assertTrue(revision.validate_candidate(record, root))
            record["display_text"] += " 摘要级别支持；全文未取得"
            self.assertFalse(revision.validate_candidate(record, root))
            other.update(access_level="unavailable", observed_support="", locator="", relation="supports",
                         applicability="全文及摘要均受限")
            self.assertTrue(revision.validate_candidate(record, root))
            other.update(relation="unresolved")
            self.assertTrue(revision.validate_candidate(record, root))
            record["display_text"] += " 全文及摘要均受限"
            result = revision.save_candidate(root, record)
            self.assertEqual(result["reading_coverage"], {"inspected": 1, "abstract_only": 0, "unavailable": 1})

    def test_query_to_save_preserves_all_papers_across_calls_without_storing_manuscript(self):
        import literature_query as query, revision_check as revision, load_skill_resources as loader
        import io
        from contextlib import redirect_stdout
        record, note, other = self.reading_case()
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp), \
                patch.dict(os.environ, CODEX_THREAD_ID="test-pp-reading"):
            root = Path(tmp) / "work"
            root.mkdir()
            for doi in ("10.1234/test", "10.1234/new"):
                buffer = io.StringIO()
                lookup = dict(status="candidates", records=[{"doi": doi}, {"doi": doi.upper()}])
                with patch.object(query, "query_crossref", return_value=lookup), redirect_stdout(buffer), \
                        patch.object(sys, "stdin", io.StringIO(record["source_text"])):
                    self.assertEqual(query.main(["--query", "adaptation", "--brief", "--for-passage",
                                                 "--project-root", str(root)]), 0)
                self.assertEqual(json.loads(buffer.getvalue())["paper_ids"], [doi])
            _, db = loader._scope_store(root)
            for secret in (doi, "adaptation", record["source_text"]):
                self.assertNotIn(secret.encode(), db.read_bytes())
            note.pop("search")
            for alt in (record, dict(record, evidence_review=[dict(note, action="reuse")])):
                with self.assertRaisesRegex(revision.EvidenceRequired, "paper"):
                    revision.save_candidate(root, alt)
            note["action"] = "reuse"  # No new lookup in the control contexts.
            with patch.dict(os.environ, CODEX_THREAD_ID="elsewhere"):
                self.assertFalse(revision.validate_candidate(record, root))
            self.assertFalse(revision.validate_candidate(record, Path(tmp)))
            self.assertFalse(revision.validate_candidate(dict(record, source_text="另一段。",
                display_text=record["display_text"].replace(record["source_text"], "另一段。")), root))
            note["sources"].append(other)
            self.assertFalse(revision.validate_candidate(record, root))
            note["sources"].pop()
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE reading_scope SET expires=0")
            conn.close()
            self.assertFalse(revision.validate_candidate(record, root))

    def test_polish_after_checked_retrieval_keeps_new_queries_open(self):
        import revision_check as revision, load_skill_resources as loader, review_evidence as review
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp):
            root = Path(tmp) / "work"
            root.mkdir()
            original = record["source_text"]
            review.passage_papers(root, original, register=["10.1234/test", "10.1234/new"], issue=note["issue_id"])
            saved = revision.save_candidate(root, record)
            assent, decision = "再顺一下。", "内容通过。"
            entry = loader.language_entry("manuscript-writing", ["axes.task.confirmed-polish"], assent,
                                          root, confirmation=decision, batch=saved["path"])
            request = {"source_text": original, "display_text": record["display_text"],
                       "batch_path": saved["path"], "expected_sha256": saved["sha256"],
                       "language_only_request": assent, "content_confirmation": decision, "language_entry": entry}
            self.assertFalse(revision.validate_candidate(request, root))
            packet = dict(passage_key=review.bind_passage(root, original), opened=["pmid:321"],
                          partial=False, search_rows=0, uncertain=0, unavailable=0)
            with patch.dict(os.environ, PP_HOST_REVIEW=json.dumps(packet)):
                with self.assertRaisesRegex(revision.EvidenceRequired, "pmid:321"):
                    revision.save_candidate(root, request)
            review.passage_papers(root, original, register=[], issue="new-claim")
            with self.assertRaises(revision.EvidenceRequired):
                revision.save_candidate(root, request)

    def test_version_identity_and_inconsistent_search_claims(self):
        import revision_check as revision
        record, note, other = self.reading_case()
        note["sources"].append(other)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for hits in ([], None, [" "], "10.1234/test", ["arXiv:2101.00001v2"], [None]):
                with patch.dict(note["search"], hits=hits):
                    self.assertTrue(revision.validate_candidate(record, root))
            with patch.dict(note["search"], status="not_found"):
                self.assertTrue(revision.validate_candidate(record, root))
            other.update(paper_id="arXiv:2101.00001v1", reference="https://arxiv.org/abs/2101.00001v1")
            note["search"]["hits"] = ["arXiv:2101.00001v2"]
            self.assertTrue(revision.validate_candidate(record, root))
            note["search"]["hits"] = ["arXiv:2101.00001v1"]
            self.assertFalse(revision.validate_candidate(record, root))

    def test_new_external_lookup_needs_a_hit_list_even_when_one_source_was_read(self):
        import revision_check as revision
        record, note, _ = self.reading_case()
        note.pop("search")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIn("search", str(revision.validate_candidate(record, root)))
            note["action"] = "reuse"
            self.assertFalse(revision.validate_candidate(record, root))
            note["sources"][0].update(paper_id="10.1234/wrong")
            self.assertTrue(revision.validate_candidate(record, root))

    def test_unavailable_only_permits_explicitly_unresolved_access(self):
        import revision_check as revision
        record, note, _ = self.reading_case()
        note["search"]["hits"] = ["10.1234/test"]
        note["sources"][0].update(access_level="unavailable", locator="", observed_support="",
            relation="unresolved", applicability="publisher denied access")
        record["display_text"] += " publisher denied access " + note["coverage_limit"]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(revision.validate_candidate(record, tmp))
            note.update(action="blocked", barrier="access", evidence_status="UNRESOLVED")
            self.assertFalse(revision.validate_candidate(record, tmp))
            note["search"]["hits"].append("10.1234/new")
            self.assertTrue(revision.validate_candidate(record, tmp))

    def check_delivery(self, checks, notes="", **record):
        return module("review_evidence").check_candidate(
            {"evidence_review": checks, **record}, original="第一句来自原稿。", notes=notes)

    def test_candidate_cannot_substitute_read_receipts_or_intentions_for_action(self):
        note = evidence_note()
        note.update(action="read", sources=[], search_note="Should look for direct support.")
        self.assertTrue(module("review_evidence").validate_record(note)["record_complete"])
        for invalid in ([], [note], [dict(note, action="loaded")], True, [{"read_complete": True}]):
            self.assertTrue(self.check_delivery(invalid))
        for level in ("snippet", "unavailable"):
            brief = evidence_note()
            brief["sources"][0]["access_level"] = level
            if level == "unavailable":
                brief["sources"][0].update(locator="", observed_support="")
            self.assertTrue(self.check_delivery([dict(brief, action="read")], str(brief)))

    def test_direct_reuse_requires_visible_location_excerpt_and_all_issues(self):
        note = dict(evidence_note(), action="reuse")
        source = note["sources"][0]
        notes = " ".join((source["reference"], source["locator"], source["observed_support"], note["conclusion"]))
        self.assertFalse(self.check_delivery([note], notes, evidence_issues=["REVIEW-01"]))
        for key in ("reference", "locator", "observed_support"):
            with self.subTest(key=key):
                self.assertTrue(self.check_delivery([note], notes.replace(source[key], "")))
        self.assertTrue(self.check_delivery([note, note], notes))
        errors = self.check_delivery([note], notes, evidence_issues=["REVIEW-01", "REVIEW-02"])
        self.assertIn("REVIEW-02", str(errors))
        source["relation"] = "challenges"
        self.assertFalse(self.check_delivery([dict(note, action="read", evidence_status="CONTRADICTED")], notes))
        source["access_level"] = "abstract"
        self.assertTrue(self.check_delivery([note], notes))
        self.assertFalse(self.check_delivery([note], notes + " 摘要级别支持；全文未取得"))

    def test_abstract_locator_and_access_notice_are_independent(self):
        note = dict(evidence_note(), action="reuse")
        src = note["sources"][0]
        src.update(access_level="abstract", locator="Abstract")

        def check(location, disclosure):
            notes = f"{src['reference']}（{location}） {src['observed_support']} {note['conclusion']} {disclosure}"
            return self.check_delivery([note], notes)

        for notice in ("摘要级别支持，全文未取得", "摘要级别支持；全文未取得",
                       "摘要级别支持, 全文未取得", "Abstract-level support; full text not obtained"):
            with self.subTest(notice=notice):
                self.assertEqual(check("摘要", notice), [])
                self.assertIn("show locator", str(check("", notice)))
        self.assertIn("disclose abstract-only", str(check("摘要", "摘要级别支持")))
        src["locator"] = "摘要"
        self.assertEqual(check("Abstract", "摘要级别支持，全文未取得"), [])
        self.assertIn("show locator", str(check("Methods", "摘要级别支持；全文未取得")))

    def test_abstract_alias_is_limited_to_section_labels(self):
        note = dict(evidence_note(), action="reuse")
        src = note["sources"][0]
        src.update(locator="Abstract", observed_support="Abstract text.")
        notes = f"{src['reference']}（摘要） 摘要 text. {note['conclusion']}"
        self.assertIn("show observed_support", str(self.check_delivery([note], notes)))
        src.update(locator="Abstract, line 5", observed_support="Original text.")
        notes = f"{src['reference']}（摘要） Original text. {note['conclusion']}"
        self.assertIn("show locator", str(self.check_delivery([note], notes)))

    def test_managed_context_abstract_needs_a_location_besides_disclosure(self):
        review = module("review_evidence")
        key = "a" * 64
        receipt = dict(passage_key=key, opened=["10.1234/test"], partial=True,
                       search_rows=1, uncertain=0, unavailable=0)
        src = dict(evidence_note()["sources"][0], relation="context", reference="10.1234/test",
                   access_level="abstract", locator="Abstract")
        notes = " ".join((src["reference"], src["observed_support"], src["applicability"]))
        with patch.dict(os.environ, PP_HOST_REVIEW=json.dumps(receipt)):
            self.assertEqual(review._host_check(key, [src], notes + "（摘要）", {}, []), [])
            self.assertTrue(review._host_check(key, [src], notes + " Abstract-level support; full text not obtained", {}, []))

    def test_inspected_passage_needs_the_recommendation_where_the_author_can_read_it(self):
        note = dict(evidence_note(), action="read",
                    conclusion="Keep the revised scale name here because the items changed.")
        source = note["sources"][0]
        evidence = " ".join((source["reference"], source["locator"], source["observed_support"]))
        for action in ("read", "reuse"):
            with self.subTest(action=action):
                check = dict(note, action=action)
                errors = self.check_delivery([check], evidence)
                self.assertIn("conclusion", str(errors))
                self.assertIn("REVIEW-01", str(errors))
                for key in ("observed_support", "locator", "reference"):
                    self.assertTrue(self.check_delivery([dict(check, conclusion=source[key])], evidence))
                self.assertFalse(self.check_delivery([check], evidence + "\n" + note["conclusion"]))
        other = dict(note, issue_id="REVIEW-02", conclusion="Drop the version-specific reliability claim.")
        notes = evidence + "\n" + note["conclusion"]
        self.assertIn("REVIEW-02", str(self.check_delivery([note, other], notes)))
        self.assertFalse(self.check_delivery([note, other], notes + "\n" + other["conclusion"]))

    def test_absent_public_paper_cannot_replace_a_lookup_at_delivery(self):
        import revision_check as revision
        record, note, _ = self.reading_case()
        note.pop("search")
        note.update(action="blocked", barrier="missing_material", sources=[], evidence_status="UNRESOLVED",
                    coverage_limit="未附全文或完整题录。", search_note="只查过本地稿件")
        record["display_text"] += note["coverage_limit"]
        for issues in ([note["issue_id"]], []):
            with self.subTest(issues=issues), patch.dict(record, evidence_issues=issues), \
                    tempfile.TemporaryDirectory() as root:
                with self.assertRaises(revision.EvidenceRequired) as exc:
                    revision.save_candidate(root, record)
                error = exc.exception.result()
                self.assertIn("search", " ".join(error["errors"]))
                self.assertIn("author_material", error["literature_support"])
                self.assertFalse(list(Path(root).glob("*.txt")))
        with tempfile.TemporaryDirectory() as root:
            note.update(action="search", search={"source": "OpenAlex", "query": "adaptation validation",
                                                 "status": "not_found"},
                        coverage_limit="检索未命中，尚不能判断。")
            note.pop("barrier")
            record["display_text"] += note["coverage_limit"]
            self.assertEqual(revision.save_candidate(root, record)["status"], "CANDIDATE_SAVED")

    def test_only_named_author_materials_can_bypass_lookup_as_missing(self):
        import revision_check as revision
        record, note, _ = self.reading_case()
        note.pop("search")
        note.update(action="blocked", sources=[], evidence_status="UNRESOLVED",
                    question="作者实际使用了哪一版？", coverage_limit="还缺本研究未公开的施测问卷。")
        record["display_text"] += note["coverage_limit"]
        with tempfile.TemporaryDirectory() as root:
            for barrier in ("authorization", "offline"):
                with patch.dict(note, barrier=barrier):
                    self.assertFalse(revision.validate_candidate(record, root))
            note.update(barrier="missing_material", author_material="施测问卷")
            # This case still has an open external question. A missing private
            # item must not discharge it, even when the limitation is visible.
            self.assertIn("search", str(revision.validate_candidate(record, root)))
            record["evidence_issues"] = []
            self.assertFalse(revision.validate_candidate(record, root))
            for item in (None, " ", True, "访谈记录"):
                with self.subTest(item=item), patch.dict(note, author_material=item):
                    self.assertIn("author_material", str(revision.validate_candidate(record, root)))
            with patch.dict(note, evidence_status="ALIGNED"):
                self.assertTrue(revision.validate_candidate(record, root))
            import review_evidence as review
            errors = review.check_candidate(record, original=record["source_text"], notes=record["display_text"],
                                            planned={"evidence_issues": [note["issue_id"]]})
            self.assertIn("search", str(errors))

    def test_missing_private_record_cannot_cover_a_registered_literature_lookup(self):
        import review_evidence as review, revision_check as revision
        record, note, _ = self.reading_case()
        note.pop("search")
        record.pop("evidence_issues")
        note.update(action="blocked", barrier="missing_material", sources=[], evidence_status="UNRESOLVED",
                    author_material="研究记录", coverage_limit="未提供研究记录。")
        record["display_text"] += note["coverage_limit"]
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp):
            root = Path(tmp) / "work"
            root.mkdir()
            review.passage_papers(root, record["source_text"], register=[], issue=note["issue_id"])
            self.assertIn("search", str(revision.validate_candidate(record, root)))

    def test_access_failure_needs_an_attempt_and_is_not_a_zero_hit_search(self):
        import revision_check as revision
        record, note, _ = self.reading_case()
        note.pop("search")
        note.update(action="blocked", barrier="access", sources=[], evidence_status="UNRESOLVED",
                    coverage_limit="数据库暂时拒绝查询。")
        record["display_text"] += note["coverage_limit"]
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(revision.validate_candidate(record, root))
            search = {"source": "OpenAlex", "query": "adaptation", "status": "access_failed"}
            note.update(search=search)
            self.assertFalse(revision.validate_candidate(record, root))
            for change in ({"source": ""}, {"query": ""}, {"hits": ["10.1234/test"]}, {"status": "not_found"}):
                with self.subTest(change=change), patch.dict(search, change):
                    self.assertTrue(revision.validate_candidate(record, root))
            for action in ("search", "read", "reuse"):
                with patch.dict(note, action=action):
                    self.assertTrue(revision.validate_candidate(record, root))
            note.pop("search")
            source = dict(evidence_note()["sources"][0], reference="10.1234/test",
                          access_level="unavailable", locator="", observed_support="",
                          relation="unresolved", applicability="需要订阅")
            note.update(sources=[source])
            record["display_text"] += " 10.1234/test 需要订阅"
            self.assertFalse(revision.validate_candidate(record, root))

    def test_search_and_access_limits_are_distinct_from_positive_support(self):
        note = dict(evidence_note(), action="search", sources=[])
        limit = note["coverage_limit"] + " " + note["conclusion"]
        self.assertTrue(self.check_delivery([note], limit))
        note["search"] = {"source": "OpenAlex", "query": "adaptation validation", "status": "not_found"}
        self.assertFalse(self.check_delivery([note], limit))
        for check in (note, dict(note, action="blocked", barrier="access")):
            self.assertTrue(self.check_delivery([check], note["coverage_limit"]))
            self.assertTrue(self.check_delivery([dict(check, conclusion=note["coverage_limit"])], limit))
        self.assertTrue(self.check_delivery([note], ""))
        self.assertTrue(self.check_delivery([dict(note, evidence_status="ALIGNED")], limit))
        for status in ("error", "invalid_input", "candidates"):
            note["search"]["status"] = status
            self.assertTrue(self.check_delivery([note], limit))
        self.assertTrue(self.check_delivery([dict(note, action="blocked")], limit))
        self.assertTrue(self.check_delivery([dict(note, action="blocked", barrier="access")], limit))
        note.pop("search")  # Offline before any candidates were returned.
        self.assertFalse(self.check_delivery([dict(note, action="blocked", barrier="offline")], limit))
        self.assertTrue(self.check_delivery([dict(note, action="blocked", barrier="access")], limit))

    def test_internal_check_must_point_back_to_the_actual_material(self):
        note = dict(evidence_note(), action="internal")
        note["sources"][0].update(reference="original", access_level="excerpt", locator="第一段", observed_support="来自原稿")
        self.assertFalse(self.check_delivery([note], ""))
        self.assertTrue(self.check_delivery([note], "", evidence_issues=["REVIEW-01"]))
        for action in ("reuse", "read"):
            self.assertTrue(self.check_delivery([dict(note, action=action)], "第一段 来自原稿",
                                                evidence_issues=["REVIEW-01"]))
        note["sources"][0]["observed_support"] = "这句不在原稿"
        self.assertTrue(self.check_delivery([note], ""))

    def test_screened_but_inapplicable_papers_are_not_a_positive_match(self):
        note = dict(evidence_note(), action="search",
                    search={"source": "OpenAlex", "query": "adaptation validation", "status": "candidates"})
        source = note["sources"][0]
        source["relation"] = "context"
        notes = " ".join((note["coverage_limit"], source["reference"], source["locator"],
                          source["observed_support"], note["conclusion"]))
        self.assertTrue(self.check_delivery([note], notes))
        note["search"]["hits"] = [source["reference"]]
        self.assertFalse(self.check_delivery([note], notes))
        self.assertTrue(self.check_delivery([dict(note, sources=[])], notes))
        source["access_level"] = "snippet"
        self.assertTrue(self.check_delivery([note], notes))

    def test_full_review_does_not_require_project_or_allow_writing(self):
        guards = module('workflow_guards')
        for active in (False, True):
            with self.subTest(active=active):
                result = guards.decide_project_mode(task='evidence_audit', scope='full_manuscript',
                    journal_status='USER_CONFIRMED', project_mode_active=active)
                self.assertEqual(result.status, 'READ_ONLY_AUDIT')
                self.assertFalse(result.writing_allowed)

    def test_external_resources_are_conditional_and_under_budget(self):
        loader = module('load_skill_resources')
        base = loader.load_skill_resources(skill='evidence-audit', selectors=[])
        self.assertTrue(any(r.relative_path.endswith('review-workflow.md') for r in base.resources))
        self.assertFalse(any(r.relative_path.endswith('external-evidence.md') for r in base.resources))
        full = loader.load_skill_resources(skill='evidence-audit', selectors=[
            'axes.paper_type.empirical', 'axes.design_tags.survey', 'axes.design_tags.experiment',
            'axes.design_tags.behavioral-task', 'axes.scope.full', 'axes.risk_threshold.all',
            'conditional_loads.external_evidence', 'shared_loads.evidence', 'shared_loads.source_authority'])
        self.assertLessEqual(full.total_chars, RESOURCE_BUDGET)
        self.assertTrue(any(r.relative_path.endswith('external-evidence.md') for r in full.resources))
        self.assertTrue(any(r.relative_path.endswith('evidence-note.md') for r in full.resources))
        self.assertFalse(any('journal-fit-style' in r.relative_path for r in full.resources))

    def test_complete_record_does_not_claim_scientific_verification(self):
        result = module('review_evidence').validate_record(evidence_note())
        self.assertTrue(result['record_complete'], result)
        self.assertFalse(result['scientific_verification'])
        self.assertTrue(result['limitations'])

    def test_missing_source_locator_cannot_be_complete(self):
        record = evidence_note()
        record['sources'][0]['locator'] = ''
        result = module('review_evidence').validate_record(record)
        self.assertFalse(result['record_complete'])
        self.assertTrue(any('locator' in error for error in result['errors']))

    def test_duplicate_source_ids_are_rejected(self):
        record = evidence_note()
        record['sources'].append(copy.deepcopy(record['sources'][0]))
        result = module('review_evidence').validate_record(record)
        self.assertFalse(result['record_complete'])

    def test_abstract_and_snippet_access_are_disclosed_not_reclassified(self):
        for access in ('abstract', 'snippet'):
            record = evidence_note()
            record['sources'][0]['access_level'] = access
            original = copy.deepcopy(record)
            result = module('review_evidence').validate_record(record)
            self.assertTrue(result['record_complete'], result)
            self.assertTrue(any(access in item for item in result['limitations']))
            self.assertEqual(record, original)

    def test_unavailable_source_does_not_require_fabricated_support(self):
        record = evidence_note()
        record['sources'][0].update(access_level='unavailable', locator='', observed_support='')
        result = module('review_evidence').validate_record(record)
        self.assertTrue(result['record_complete'], result)
        record['sources'][0]['observed_support'] = 'Pretended full-text result'
        self.assertFalse(module('review_evidence').validate_record(record)['record_complete'])

    def test_offline_unresolved_note_can_be_complete_without_sources(self):
        record = evidence_note()
        record.update(sources=[], search_note='User requested offline review.',
                      coverage_limit='No external verification performed.')
        result = module('review_evidence').validate_record(record)
        self.assertTrue(result['record_complete'], result)
        self.assertFalse(result['scientific_verification'])

    def test_validator_does_not_choose_or_overwrite_model_conclusion(self):
        for status in ('ALIGNED', 'BOUNDED', 'CONDITIONAL', 'UNRESOLVED', 'CONTRADICTED', 'OUTSIDE_EVIDENCE'):
            record = evidence_note()
            record['evidence_status'] = status
            original = copy.deepcopy(record)
            result = module('review_evidence').validate_record(record)
            self.assertTrue(result['record_complete'], result)
            self.assertEqual(record, original)
            self.assertNotIn('recommended_action', result)

    def test_malformed_records_return_diagnostics(self):
        for record in (None, [], {}, {'sources': 1}, {'sources': [None]}):
            with self.subTest(record=record):
                self.assertFalse(module('review_evidence').validate_record(record)['record_complete'])

    def test_invalid_controlled_fields_are_rejected(self):
        for field, value in [('access_level', 'read_it_somewhere'), ('relation', 'definitely_true')]:
            record = evidence_note()
            record['sources'][0][field] = value
            self.assertFalse(module('review_evidence').validate_record(record)['record_complete'])
        record = evidence_note()
        record['evidence_status'] = 'ACCEPTED_BY_JOURNAL'
        self.assertFalse(module('review_evidence').validate_record(record)['record_complete'])

    def test_cli_reads_stdin_without_creating_files(self):
        script = ROOT / 'scripts' / 'review_evidence.py'
        self.assertTrue(script.is_file(), 'Missing evidence-note CLI')
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, '-X', 'utf8', str(script), '--record', '-'],
                input=json.dumps(evidence_note()), text=True, encoding='utf-8', capture_output=True, cwd=tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertFalse(json.loads(result.stdout)['scientific_verification'])

    def test_cli_invalid_json_is_bounded(self):
        script = ROOT / 'scripts' / 'review_evidence.py'
        self.assertTrue(script.is_file(), 'Missing evidence-note CLI')
        result = subprocess.run([sys.executable, '-X', 'utf8', str(script), '--record', '-'],
            input='{', text=True, encoding='utf-8', capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
