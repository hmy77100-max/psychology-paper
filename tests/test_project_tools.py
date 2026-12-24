import json
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
INIT = PLUGIN_ROOT / "scripts" / "init_project.py"
VALIDATE = PLUGIN_ROOT / "scripts" / "validate_project.py"
RULES = PLUGIN_ROOT / "skills" / ".shared" / "core" / "state-consistency.md"


def run_script(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        check=False,
    )


def read_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise AssertionError("state file lacks frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise AssertionError("state file frontmatter is unclosed")
    return json.loads(text[4:end]), text[end + 5:]


def write_frontmatter(path: Path, state: dict[str, object], body: str) -> None:
    path.write_text(
        "---\n" + json.dumps(state, ensure_ascii=False, indent=2) + "\n---\n" + body,
        encoding="utf-8",
    )


def local_candidate(root, number, source, spans, original):
    # Reproduce the already-issued filename independently of the importer.
    identity = (["source_text", original] if source is None else
                [os.path.normcase(str(source.resolve())), hashlib.sha256(source.read_bytes()).hexdigest(), spans])
    key = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()[:16]
    path = root / f"{number}-candidate-{key}.txt"
    path.write_text(f"中文原文\n{original}\n修改后中文\n作者已编辑。\n必要说明\n保持原意。", encoding="utf-8")
    return path


class ProjectToolTests(unittest.TestCase):
    def journal(self, root, record, *args, ok=True):
        run = subprocess.run([sys.executable, "-X", "utf8", str(INIT.with_name("revision_check.py")),
                              "journal", "--project-root", str(root), "--save", "--record", "-", *args],
                             input=json.dumps(record), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode == 0, ok, run.stderr + run.stdout)
        return json.loads(run.stdout)

    def observation_record(self):
        return {"journal_name": "Example", "display_text": "\n研究中的具体条件\n|问题|取舍|\n|---|---|\n|一|A|  \n",
                "observed_style": [{"dimension": "证据综合", "source": "10.1111/example §3",
                    "observation": "先对照两个条件", "implication": "本稿可保留例外",
                    "sections": ["review-body"]}]}

    def test_journal_legacy_observations_keep_sources_and_skip_unrelated_policy(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            paper = root / "paper.txt"
            paper.write_bytes(b"untouched")
            self.create_project(root, paper, "--journal", "Example")
            state = root / ".psychology-paper" / "PROJECT.md"
            profile = state.with_name("JOURNAL_PROFILE.md")
            data, body = read_frontmatter(state)
            data["optional_state_files"]["journal_profile"] = str(profile)
            write_frontmatter(state, data, body)
            row = {"doi": "10.1111/example", "focus": "条件比较"}
            write_frontmatter(profile, {"status": "approved", "journal_name": "Example",
                "observed_style": [row]}, "## 二、写作基准\n保留具体实验条件。\n## 三、官方要求\n不应加载")
            def guidance():
                return run_script(INIT.with_name("load_skill_resources.py"),
                    "--project-root", raw, "--skill", "manuscript-writing",
                    "--select", "axes.task.local-edit", "--select", "axes.section.review-body")
            r = guidance()
            self.assertEqual(r.returncode, 0, r.stderr)
            block = json.loads(r.stdout.splitlines()[-1])["journal_guidance"]
            self.assertEqual(block["observed_style"], [row])
            self.assertIn("保留具体实验条件", str(block))
            self.assertNotIn("不应加载", str(block))
            data["journal"]["name"] = "New"
            write_frontmatter(state, data, body)
            self.assertNotIn("保留具体实验条件", guidance().stdout)

    def test_journal_preserves_shown_observations_and_requires_matching_confirmation(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            directory = root / ".psychology-paper"
            profile = directory / "JOURNAL_PROFILE.md"
            record = self.observation_record()
            bad = self.observation_record()
            del bad["observed_style"][0]["observation"]
            self.journal(root, bad, ok=False)
            self.assertFalse(directory.exists())
            budget = {"limit": 5000, "source_url": "https://example.org/guide", "unit": "words"}
            shown = self.journal(root, dict(record, body_budget=budget))
            draft = directory / "JOURNAL_PROFILE.candidate.md"
            self.assertFalse(profile.exists())
            self.assertFalse((directory / "PROJECT.md").exists())
            self.assertIn(record["display_text"], shown["display_text"])
            self.assertIn("本稿可保留例外", shown["display_text"])
            self.assertEqual(read_frontmatter(draft)[1], shown["display_text"])
            approve = ("--intent", "APPROVE_CURRENT", "--author-response", "保留这份档案")
            ref = {"sha256": shown["sha256"]}
            self.journal(root, ref, "--intent", "APPROVE_CURRENT", ok=False)
            self.journal(root, dict(ref, display_text="换一版"), *approve, ok=False)
            before = draft.read_bytes()
            draft.write_bytes(before + b"edit")
            self.journal(root, ref, *approve, ok=False)
            self.assertFalse(profile.exists())
            draft.write_bytes(before)
            saved = self.journal(root, ref, *approve)
            self.assertEqual(saved["status"], "JOURNAL_APPROVED")
            self.assertFalse(draft.exists())
            data, body = read_frontmatter(profile)
            self.assertEqual(data["observed_style"], record["observed_style"])
            self.assertEqual(body, shown["display_text"])
            self.assertEqual(data["scope"], "standalone")
            self.assertEqual(data["status"], "approved")
            self.assertFalse((directory / "PROJECT.md").exists())
            old = profile.read_bytes()
            next_draft = self.journal(root, dict(record, display_text="下一版"))
            self.assertEqual(read_frontmatter(draft)[0]["body_budget"], budget)
            self.assertEqual(profile.read_bytes(), old)
            self.journal(root, ref, *approve, ok=False)
            profile.write_bytes(old + b"\nextra")
            self.journal(root, {"sha256": next_draft["sha256"]}, *approve, ok=False)
            self.assertEqual(profile.read_bytes(), old + b"\nextra")

    def test_journal_links_existing_project_only_on_approval_and_never_switches_target(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manuscript = root / "paper.txt"
            manuscript.write_bytes(b"untouched")
            self.create_project(root, manuscript, "--journal", "Example")
            state = root / ".psychology-paper" / "PROJECT.md"
            before = state.read_bytes()
            record = self.observation_record()
            self.journal(root, dict(record, journal_name="Another"), ok=False)
            draft = self.journal(root, record)
            self.assertEqual(state.read_bytes(), before)
            self.journal(root, {"sha256": draft["sha256"]}, "--intent", "APPROVE_CURRENT",
                         "--author-response", "按这个")
            project = read_frontmatter(state)[0]
            profile = root / project["optional_state_files"]["journal_profile"]
            self.assertEqual(read_frontmatter(profile)[1], draft["display_text"])
            self.assertEqual(read_frontmatter(profile)[0]["scope"], "project")
            self.assertEqual(run_script(VALIDATE, "--project-root", str(root)).returncode, 0)
            self.assertEqual(manuscript.read_bytes(), b"untouched")
            state.unlink()
            self.journal(root, record, ok=False)

    def test_journal_pending_returns_version_only_and_survives_promotion(self):
        for with_approved in (False, True):
            with self.subTest(approved=with_approved), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                record = self.observation_record()
                if with_approved:
                    first = self.journal(root, record)
                    self.journal(root, {"sha256": first["sha256"]}, "--intent", "APPROVE_CURRENT",
                                 "--author-response", "原版可以。")
                record["observed_style"][0]["observation"] = "尚未通过的具体观察"
                draft = self.journal(root, record)
                paper = root / "paper.txt"
                paper.write_bytes(b"original")
                self.create_project(root, paper)
                request = ("--project-root", raw, "--skill", "manuscript-writing", "--select",
                           "axes.task.local-edit", "--select", "axes.section.review-body")
                result = run_script(INIT.with_name("load_skill_resources.py"), *request)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("尚未通过的具体观察", result.stdout)
                pending = json.loads(result.stdout.splitlines()[-1])["pending_journal"]
                self.assertEqual(pending["sha256"], draft["sha256"])
                self.assertIn("APPROVE_CURRENT", pending["next_action"])
                active = self.journal(root, {"sha256": pending["sha256"]}, "--intent", "APPROVE_CURRENT",
                                      "--author-response", "就把刚才这些写法留着吧。")
                self.assertEqual(active["display_text"], draft["display_text"])
                reread = run_script(INIT.with_name("load_skill_resources.py"), *request)
                self.assertIn("尚未通过的具体观察", reread.stdout)
                self.assertNotIn("pending_journal", reread.stdout)
                self.assertEqual(paper.read_bytes(), b"original")

    def test_journal_pending_ignored_and_approved_version_usable_across_sessions(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            record = self.observation_record()
            record["observed_style"].append(dict(record["observed_style"][0],
                sections=["discussion"], observation="仅适合讨论"))
            draft = self.journal(root, record)
            def guidance():
                result = run_script(INIT.with_name("load_skill_resources.py"),
                    "--project-root", str(root), "--skill", "manuscript-writing",
                    "--select", "axes.task.local-edit", "--select", "axes.section.review-body")
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout
            self.assertNotIn("journal_guidance", guidance())
            self.journal(root, {"sha256": draft["sha256"]}, "--intent", "APPROVE_CURRENT",
                         "--author-response", "确认")
            self.journal(root, dict(record, observed_style=[]))
            found = json.loads(guidance().splitlines()[-1])["journal_guidance"]
            self.assertEqual(found["observed_style"], record["observed_style"][:1])
            self.assertNotIn("仅适合讨论", str(found))
            paper = root / "paper.txt"
            paper.write_bytes(b"untouched")
            wrong = run_script(INIT, "--project-root", raw, "--manuscript", str(paper),
                               "--confirm-create", "--journal", "Other")
            self.assertNotEqual(wrong.returncode, 0)
            self.assertFalse((root / ".psychology-paper" / "PROJECT.md").exists())
            self.create_project(root, paper)
            self.assertEqual(json.loads(guidance().splitlines()[-1])["journal_guidance"], found)


    def test_init_keeps_only_explicit_choices_matching_verified_local_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "paper.txt"
            source.write_text("A\nB\nC", encoding="utf8")
            records = []
            for i, text in enumerate("ABC"):
                f = local_candidate(root, str(10000+i), source, [[2*i, 2*i+1]], text)
                records.append({"source": "user", "path": f.name, "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                                "author_response": "这句可以", "status": "APPROVED"})
            records[1]["sha256"] = "0" * 64
            records[2].pop("author_response")
            (root / "choices.json").write_text(json.dumps(records), encoding="utf8")
            state, errors = self.create_project(root, source, "--decisions", str(root / "choices.json"))
            units = state["revision"]["units"]
            self.assertEqual([u["status"] for u in units], ["APPROVED", "PENDING", "PENDING"])
            self.assertEqual(units[0]["author_response"], "这句可以")
            self.assertNotIn("作者已编辑", json.dumps(state, ensure_ascii=False))
            self.assertIn("10001", errors)
            self.assertIn("10002", errors)

    def create_project(self, root, source, *extra):
        before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
        result = run_script(INIT, "--project-root", str(root), "--manuscript", str(source),
                            "--confirm-create", *extra)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual({p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}, before)
        state, _ = read_frontmatter(root / ".psychology-paper" / "PROJECT.md")
        self.assertEqual(state["approved_decisions"], [])
        self.assertEqual(state["revision"]["content_revision"], 0)
        return state, result.stderr

    def test_init_recovers_only_exact_local_batches_and_reserves_numbered_txts(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "稿件.md"
            source.write_bytes("同文\r\n甲\r\n同文\r\n乙\r\n丙\r\n丁".encode("utf-8-sig"))
            first = local_candidate(root, "10000", source, [[5, 7]], "同文")
            second = local_candidate(root, "10001", source, [[3, 4], [8, 9]], "甲\n\n乙")
            third = local_candidate(root, "10002", source, [[10, 13]], "丙\n丁")
            (root / "10003-其他.TXT").write_text("资料", encoding="utf-8")
            (root / "100040.txt").write_text("资料", encoding="utf-8")
            state, warnings = self.create_project(root, source)
            self.assertFalse(warnings)
            self.assertNotIn("mode", state)
            self.assertEqual(state["issued_candidate_ids"], ["10000", "10001", "10002", "10003"])
            units = state["revision"]["units"]
            spans = {first.stem: [[5, 7]], second.stem: [[3, 4], [8, 9]], third.stem: [[10, 13]]}
            self.assertEqual({u["id"]: u["spans"] for u in units}, spans)
            for unit in units:
                self.assertEqual(unit["section"], "local")
                self.assertTrue(unit["inherited_local"])
                self.assertTrue(unit["function"] and unit["closure"])
                self.assertEqual(unit["status"], "PENDING")
                self.assertEqual(unit["candidate_location"],
                                 {"path": unit["id"] + ".txt", "heading": "修改后中文"})
            layout = state["revision"]["merge_base"]
            self.assertEqual(layout["unit_spans"], spans)
            self.assertEqual(layout["sha256"], state["source_sha256"])
            self.assertEqual(layout["source_sha256"], state["source_sha256"])
            self.assertEqual(layout["scope"], "whole")
            self.assertEqual(run_script(VALIDATE, "--project-root", str(root)).returncode, 0)

    def test_init_leaves_conflicts_pasted_and_changed_sources_unbound(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "稿件.txt"
            other = root / "同文另稿.txt"
            source.write_bytes(b"ABC")
            stale = local_candidate(root, "10000", source, [[0, 1]], "A")
            source.write_bytes(b"ABCD")
            other.write_bytes(source.read_bytes())
            unbound = [stale, local_candidate(root, "10001", other, [[0, 1]], "A"),
                       local_candidate(root, "10002", None, None, "B"),
                       local_candidate(root, "10003", source, [[1, 3]], "BC"),
                       local_candidate(root, "10004", source, [[2, 3]], "C"),
                       local_candidate(root, "10005", source, [[0, 1]], "D"),
                       local_candidate(root, "10006", source, [[3, 4]], "D")]
            (root / "10006-other.txt").write_bytes(b"mine")
            state, warnings = self.create_project(root, source, "--mode", "local-edit")
            self.assertEqual(state["mode"], "local-edit")
            self.assertEqual(state["issued_candidate_ids"], [p.name[:5] for p in unbound])
            self.assertEqual(state["revision"]["units"], [])
            for path in unbound:
                self.assertIn(path.name, warnings)
            for reason in ("pasted", "overlap", "number", "source"):
                self.assertIn(reason, warnings.lower())

    def test_init_recovers_stripped_edges_only_when_the_original_key_proves_the_offsets(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "draft.txt"
            source.write_bytes(b"  A\nKEEP\nB \n")
            spans = [[0, 3], [9, 12]]
            inherited = local_candidate(root, "10000", source, spans, "A\n\nB")
            forged = local_candidate(root, "10001", source, [[2, 4]], "B")
            state, warnings = self.create_project(root, source)
            self.assertEqual(state["revision"]["merge_base"]["unit_spans"], {inherited.stem: spans})
            self.assertIn(forged.name, warnings)
            self.assertNotIn(inherited.name, warnings)

    def test_init_checks_complete_word_extraction_before_recovering_batches(self):
        for case in ("explicit", "conventional", "partial", "missing", "external"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as raw:
                root = Path(raw) / "work"
                root.mkdir()
                source = root / "投稿.docx"
                with ZipFile(source, "w") as package:
                    package.writestr("word/document.xml",
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        '<w:body><w:p><w:r><w:t>甲</w:t></w:r></w:p><w:p><w:r><w:t>乙</w:t></w:r></w:p>'
                        '<w:p><w:r><w:t>丙</w:t></w:r></w:p></w:body></w:document>')
                candidate = local_candidate(root, "10000", source, [[0, 1], [2, 3]], "甲\n\n乙")
                extract = (root.parent if case == "external" else root) / (
                    "投稿_核对文本.txt" if case == "conventional" else "全文.txt")
                if case != "missing":
                    extract.write_text("甲\n乙" if case == "partial" else "甲\n乙\n丙", encoding="utf-8")
                args = [] if case in {"missing", "conventional"} else ["--extraction", str(extract)]
                state, warnings = self.create_project(root, source, *args)
                self.assertEqual(state["issued_candidate_ids"], ["10000"])
                flow = state["revision"]
                if case in {"partial", "missing", "external"}:
                    self.assertFalse(flow["units"])
                    self.assertNotIn("merge_base", flow)
                    self.assertIn(candidate.name, warnings)
                    self.assertIn("--extraction", warnings)
                else:
                    self.assertEqual(flow["merge_base"]["sha256"], hashlib.sha256(extract.read_bytes()).hexdigest())
                    self.assertEqual(flow["merge_base"]["unit_spans"], {candidate.stem: [[0, 1], [2, 3]]})
                    self.assertEqual(flow["units"][0]["candidate_location"]["path"], candidate.name)

    def test_previous_word_snippet_key_needs_unique_source_version_and_occurrence(self):
        for case in ("unique", "empty-line", "ambiguous", "first-repeated", "wrong-source", "wrong-version"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                source = root / "review.docx"
                lines = ["Title", "Passage", "Passage" if case == "ambiguous" else "Discussion"]
                if case == "first-repeated":
                    lines[0] = "Passage"
                with ZipFile(source, "w") as archive:
                    archive.writestr("word/document.xml",
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                        + "".join(f"<w:p><w:r><w:t>{s}</w:t></w:r></w:p>" for s in lines)
                        + '</w:body></w:document>')
                original = root / "unrelated.docx"
                original.write_bytes(source.read_bytes())
                f = local_candidate(root, "10000", original if case == "wrong-source" else source,
                                    [[6, 13]] if case == "empty-line" else [[0, 7]], "Passage")
                if case == "wrong-version":
                    with ZipFile(source, "a") as archive:
                        archive.writestr("part", "updated")
                text = root / "verified.txt"
                text.write_bytes(("\n\n" if case == "empty-line" else "\n").join(lines).encode())
                state, warnings = self.create_project(root, source, "--extraction", str(text))
                units = state["revision"]["units"]
                if case in ("unique", "empty-line"):
                    self.assertEqual(units[0]["spans"], [[7, 14]] if case == "empty-line" else [[6, 13]], warnings)
                    self.assertEqual(units[0]["status"], "PENDING")
                    self.assertEqual(units[0]["candidate_location"]["path"], f.name)
                else:
                    self.assertEqual(units, [])
                    self.assertIn(f.name, warnings)

    def test_init_requires_explicit_confirmation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="心理学项目-") as raw:
            root = Path(raw)
            manuscript = root / "当前稿件.txt"
            manuscript.write_text("test", encoding="utf-8")
            result = run_script(
                INIT,
                "--project-root", str(root),
                "--manuscript", str(manuscript),
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("--confirm-create is required", result.stderr)
            self.assertFalse((root / ".psychology-paper" / "PROJECT.md").exists())

    def test_init_creates_state_without_touching_manuscript(self) -> None:
        with tempfile.TemporaryDirectory(prefix="心理学项目-") as raw:
            root = Path(raw)
            manuscript = root / "当前稿件.txt"
            original = "不得修改的正文"
            manuscript.write_text(original, encoding="utf-8")
            result = run_script(
                INIT,
                "--project-root", str(root),
                "--manuscript", str(manuscript),
                "--confirm-create",
                "--journal", "Journal of Environmental Psychology",
            )
            self.assertIsInstance(result.stdout, str)
            self.assertIsInstance(result.stderr, str)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(manuscript.read_text(encoding="utf-8"), original)
            state_path = root / ".psychology-paper" / "PROJECT.md"
            self.assertTrue(state_path.exists())
            state, _ = read_frontmatter(state_path)
            self.assertEqual(state["authoritative_manuscript"], str(manuscript.resolve()))
            self.assertEqual(state["source_sha256"], hashlib.sha256(manuscript.read_bytes()).hexdigest())
            self.assertEqual(state["framing"]["status"], "UNCONFIRMED")
            self.assertEqual(state["revision"]["units"], [])
            self.assertEqual(state["journal"]["status"], "USER_CONFIRMED")
            self.assertEqual(
                state["body_budget"],
                {
                    "limit": None,
                    "unit": None,
                    "counting_scope": None,
                    "current": None,
                    "status": "UNSET",
                },
            )
            self.assertEqual(state["issued_candidate_ids"], [])
            validation = run_script(VALIDATE, "--project-root", str(root))
            self.assertEqual(validation.returncode, 0, validation.stdout + validation.stderr)
            self.assertIn("Project state valid", validation.stdout)

    def test_init_refuses_to_overwrite_existing_state(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manuscript = root / "paper.txt"
            manuscript.write_text("paper", encoding="utf-8")
            args = (
                "--project-root", str(root),
                "--manuscript", str(manuscript),
                "--confirm-create",
            )
            self.assertEqual(run_script(INIT, *args).returncode, 0)
            second = run_script(INIT, *args)
            self.assertEqual(second.returncode, 3)
            self.assertIn("already exists", second.stderr)

    def test_init_records_confirmed_journal_body_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="正文预算-") as raw:
            root = Path(raw)
            manuscript = root / "投稿稿.txt"
            manuscript.write_text("paper", encoding="utf-8")
            result = run_script(
                INIT,
                "--project-root", str(root),
                "--manuscript", str(manuscript),
                "--confirm-create",
                "--journal", "心理与行为研究",
                "--body-limit", "8000",
                "--body-unit", "characters",
                "--body-counting-scope", "main_text",
                "--current-body-count", "8455",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            state, _ = read_frontmatter(root / ".psychology-paper" / "PROJECT.md")
            self.assertEqual(
                state["body_budget"],
                {
                    "limit": 8000,
                    "unit": "characters",
                    "counting_scope": "main_text",
                    "current": 8455,
                    "status": "COMPRESSION_REQUIRED",
                },
            )

    def test_validator_uses_shared_rule_sc_001(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manuscript = root / "paper.txt"
            manuscript.write_text("paper", encoding="utf-8")
            self.assertEqual(
                run_script(
                    INIT,
                    "--project-root", str(root),
                    "--manuscript", str(manuscript),
                    "--confirm-create",
                ).returncode,
                0,
            )
            state_path = root / ".psychology-paper" / "PROJECT.md"
            state, body = read_frontmatter(state_path)
            state["current_action"] = {
                "decision_status": "CANDIDATE",
                "write_permission": "WRITE_ALLOWED",
                "source_role": "AUTHORITATIVE",
                "evidence_status": "ALIGNED",
                "evidence_boundary_applied": True,
                "patch_status": "NOT_APPLIED",
                "patch_receipt_present": False,
                "required_verification_complete": False,
                "new_patch_requested": False,
                "check_status": "NOT_APPLICABLE",
                "risk_level": "R4",
                "issue_resolved": True,
                "explicit_output_target": True,
            }
            write_frontmatter(state_path, state, body)
            result = run_script(VALIDATE, "--project-root", str(root))
            self.assertEqual(result.returncode, 1)
            self.assertIn("SC-001", result.stdout)
            self.assertIn(str(RULES.resolve()), result.stdout)

    def test_validator_rejects_duplicate_candidate_ids(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manuscript = root / "paper.txt"
            manuscript.write_text("paper", encoding="utf-8")
            self.assertEqual(
                run_script(
                    INIT,
                    "--project-root", str(root),
                    "--manuscript", str(manuscript),
                    "--confirm-create",
                ).returncode,
                0,
            )
            state_path = root / ".psychology-paper" / "PROJECT.md"
            state, body = read_frontmatter(state_path)
            state["issued_candidate_ids"] = ["41726", "41726"]
            write_frontmatter(state_path, state, body)
            result = run_script(VALIDATE, "--project-root", str(root))
            self.assertEqual(result.returncode, 1)
            self.assertIn("issued_candidate_ids", result.stdout)

    def test_state_rules_have_stable_unique_ids_and_supported_operators(self) -> None:
        rules, _ = read_frontmatter(RULES)
        rule_list = rules["rules"]
        ids = [rule["id"] for rule in rule_list]
        self.assertEqual(ids, [f"SC-{index:03d}" for index in range(1, 9)] + ['SC-011'])
        self.assertEqual(len(ids), len(set(ids)))
        supported = {"eq", "ne", "in", "not_in", "exists"}
        for rule in rule_list:
            for atom in rule.get("all", []) + rule.get("any", []):
                self.assertIn(atom["op"], supported, rule["id"])


if __name__ == "__main__":
    unittest.main()
