import json
import os
import subprocess
import sys
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CANDIDATE_IDS = PLUGIN_ROOT / "scripts" / "candidate_ids.py"
AUTHORIZATION = (
    PLUGIN_ROOT / "skills" / ".shared" / "core" / "authorization-and-state.md"
)
CANDIDATE_FORMAT = (
    PLUGIN_ROOT / "skills" / ".shared" / "output" / "candidate-format.md"
)
FULL_MANUSCRIPT = (
    PLUGIN_ROOT
    / "skills"
    / "manuscript-writing"
    / "static"
    / "fragments"
    / "tasks"
    / "full-manuscript.md"
)
WRITING_WORKFLOW = (
    PLUGIN_ROOT
    / "skills"
    / "manuscript-writing"
    / "static"
    / "core"
    / "workflow.md"
)
WRITING_SKILL = PLUGIN_ROOT / "skills" / "manuscript-writing" / "SKILL.md"


class WritingSafetyTests(unittest.TestCase):
    def test_new_candidate_id_cannot_repeat_an_existing_artifact_id(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(CANDIDATE_IDS),
                "--used", "10000",
                "--used", "41726",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1"},
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertRegex(payload["candidate_id"], r"^\d{5}$")
        self.assertNotIn(payload["candidate_id"], {"10000", "41726"})
        self.assertFalse(payload["reused_for_revision"])

    def test_revision_keeps_the_original_candidate_id(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(CANDIDATE_IDS),
                "--used", "41726",
                "--revision-of", "41726",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1"},
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["candidate_id"], "41726")
        self.assertTrue(payload["reused_for_revision"])

    def test_approval_language_uses_generic_intents_and_advances(self) -> None:
        text = AUTHORIZATION.read_text(encoding="utf-8")
        self.assertIn("APPROVE_CURRENT_AND_ADVANCE", text)
        self.assertIn("下一步", text)
        self.assertIn("generic intent", text)
        self.assertIn("user-specific", text)

    def test_next_does_not_implicitly_approve_without_confirmed_phrase_mapping(self) -> None:
        text = AUTHORIZATION.read_text(encoding="utf-8")
        self.assertIn("ADVANCE_ONLY", text)
        self.assertIn("explicitly approved phrase mapping", text)
        self.assertNotIn('a standalone “下一步” belongs here', text)

    def test_full_manuscript_order_follows_author_and_keeps_dependencies(self) -> None:
        text = FULL_MANUSCRIPT.read_text(encoding="utf-8")
        self.assertIn("author's chosen sequence", text)
        self.assertIn("not a prerequisite for drafting", text)
        self.assertIn("invalidate affected abstract/keywords", text)
        self.assertNotIn("stage error blocks", text)

    def test_user_facing_output_is_natural_language_and_preview_is_short(self) -> None:
        text = CANDIDATE_FORMAT.read_text(encoding="utf-8")
        self.assertIn("Do not expose internal field names", text)
        self.assertIn("300 Chinese characters", text)

    def test_candidate_handoff_registers_one_editable_txt_per_batch(self) -> None:
        text = CANDIDATE_FORMAT.read_text(encoding="utf-8")
        for phrase in ("candidate --save", "same TXT", "next batch", "侧边栏", "最后保存的文字"):
            self.assertIn(phrase, text)
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("decision --save --intent APPROVE_CURRENT --version", readme)
        self.assertNotIn("Before creating a new writing artifact, run `candidate_ids.py`", WRITING_SKILL.read_text(encoding="utf-8"))

    def test_literature_permission_is_reused_but_does_not_imply_adoption(self) -> None:
        text = WRITING_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("existing literature authorization", text)
        self.assertIn("Reuse a known scope and proceed", text)
        self.assertIn("ask only when a material scope is missing or changes", text)
        self.assertIn("Search permission never implies adoption or insertion into the manuscript", text)
        self.assertIn("proposed citations in revision candidates", text)

    def test_evidence_caveat_has_no_position_quota_or_repeated_audit(self) -> None:
        text = WRITING_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("no location or sentence quota", text)
        self.assertIn("Do not repeat the full audit explanation", text)
        self.assertNotIn("one manuscript home", text)

    def test_writing_skill_allocates_candidate_ids(self) -> None:
        text = WRITING_SKILL.read_text(encoding="utf-8")
        self.assertIn("candidate_ids.py", text)

    def test_word_handoff_reuses_submission_layout_with_an_apa_fallback(self) -> None:
        profile = (PLUGIN_ROOT / "skills/journal-fit-style/static/fragments/confirmed-journal.md").read_text(encoding="utf-8")
        self.assertIn("manuscript layout or template", profile)
        word = WRITING_SKILL.read_text(encoding="utf-8")
        for phrase in ("write_merged_docx", "general-purpose Word", "just export",
                       "If no layout was specified, use APA manuscript formatting", "exported copy in place"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, word)


if __name__ == "__main__":
    unittest.main()
