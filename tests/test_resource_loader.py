import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
LOADER_PATH = PLUGIN_ROOT / "scripts" / "load_skill_resources.py"
# Project validation budget for a selected load or an individual stage.
# The runtime default stays unlimited. An explicit caller limit is exact.
RESOURCE_BUDGET = 24_000
sys.path.insert(0, str(LOADER_PATH.parent))
IMPLEMENTED_SKILLS = (
    "psychology-paper",
    "journal-fit-style",
    "evidence-audit",
    "manuscript-writing",
)
DIRECT_MARKDOWN_RESOURCE_LINK = re.compile(
    r"\]\((?!https?://|file:|/|[A-Za-z]:[\\/])[^)]+\.md(?:#[^)]+)?\)",
    re.IGNORECASE,
)


def import_loader():
    if not LOADER_PATH.is_file():
        raise AssertionError(f"resource loader is missing: {LOADER_PATH}")
    spec = importlib.util.spec_from_file_location("load_skill_resources", LOADER_PATH)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot import resource loader: {LOADER_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ResourceLoaderTests(unittest.TestCase):
    def test_review_body_selects_paragraph_logic_once_without_discussion(self):
        loader = import_loader()
        for tasks in ([], ["axes.task.local-edit"]):
            with self.subTest(tasks=tasks):
                result = loader.load_skill_resources(skill="manuscript-writing",
                    selectors=[*tasks, "axes.section.review-body"])
                paths = [r.relative_path for r in result.resources]
                self.assertEqual(paths.count("static/core/paragraph-logic.md"), 1)
                self.assertNotIn("static/fragments/sections/discussion.md", paths)

    def test_journal_guidance_and_pdf_names_share_the_direct_receipt_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve() / "paper"
            profile = root / ".psychology-paper" / "JOURNAL_PROFILE.md"
            profile.parent.mkdir(parents=True)
            observed = {"dimension": "citation", "source": "https://example.org/test §2",
                        "observation": "TESTOBS", "implication": "TESTAPP", "sections": ["review-body"]}
            data = {"scope": "standalone", "journal_name": "Example", "status": "approved",
                    "observed_style": [observed]}
            profile.write_text("---\n" + json.dumps(data) + "\n---\nPrivate profile body", encoding="utf-8")
            (root / "sample.pdf").touch()

            def snapshot():
                return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")}

            before = snapshot()
            for task in ("local-edit", "section-rewrite", "full-manuscript"):
                with self.subTest(task=task):
                    result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(LOADER_PATH),
                        "--skill", "manuscript-writing", "--select", "axes.task." + task,
                        "--select", "axes.section.review-body", "--project-root", str(root),
                        "--author-request", "修改综述 " + task], cwd=directory,
                        env=dict(os.environ, TMPDIR=directory, TEMP=directory, TMP=directory),
                        capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("Private profile body", result.stdout)
                    scope = json.loads(result.stdout.splitlines()[-1])
                    self.assertEqual(scope["project_pdf_names"], ["sample.pdf"])
                    self.assertEqual(scope["journal_guidance"]["observed_style"], [observed])
                    self.assertEqual(before, snapshot())

    def test_journal_guidance_only_when_ordinary_delivery_is_complete(self):
        loader = import_loader()
        guidance = {"journal_guidance": {"journal_name": "Example", "observed_style": [{"observation": "TESTOBS"}]}}
        with tempfile.TemporaryDirectory() as directory, patch.object(tempfile, "tempdir", directory), \
                patch("project_state.journal_guidance", create=True, return_value=guidance) as lookup:
            root = Path(directory).resolve() / "paper"
            root.mkdir()
            common = ["--skill", "manuscript-writing", "--project-root", str(root),
                      "--select", "axes.section.introduction"]

            def load(*flags, code=0):
                with patch("sys.stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(loader.main([*common, *flags]), code)
                    return out.getvalue()

            for task in ("translation", "confirmed-polish"):
                with patch.object(loader, "language_entry", return_value="test-key"):
                    text = load("--select", "axes.task." + task, "--language-only-request", "仅处理语言")
                    self.assertEqual(json.loads(text.splitlines()[-1]), {"language_entry": "test-key"})
            ordinary = ["--select", "axes.task.section-rewrite", "--author-request", "改写引言"]
            for mode in ("--describe", "--list-selectors"):
                load(*ordinary, mode)
            context = [*ordinary, "--context-id", "journal-test"]
            plan = json.loads(load(*context, "--plan"))
            load(*context, "--check-coverage", code=1)
            receipts = []
            path = Path(directory) / "receipts.json"
            for stage in plan["stages"]:
                path.write_text(json.dumps(receipts), encoding="utf-8")
                result = json.loads(load(*context, "--stage", str(stage["id"]), "--receipts", str(path)))
                self.assertNotIn("journal_guidance", result)
                receipts.append(dict(result["receipt_template"], read_complete=True, output_ref=str(stage["id"])))
            lookup.assert_not_called()
            path.write_text(json.dumps(receipts), encoding="utf-8")
            final = json.loads(load(*context, "--check-coverage", "--receipts", str(path)))
            self.assertEqual(final["status"], "ACKNOWLEDGED")
            lookup.assert_called_once_with(root, "introduction")
            self.assertEqual(final["journal_guidance"], guidance["journal_guidance"])

    def test_first_direct_revision_shows_project_pdf_names_only(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory).resolve()
            root = work / "当前稿件"
            root.mkdir()
            (work / "另一稿.pdf").touch()
            (root / "子目录.pdf").mkdir()
            (root / "子目录.pdf" / "嵌套.pdf").touch()
            (root / "原稿.txt").touch()
            (root / "附文.pdf").write_bytes(b"PRIVATE CONTENT")
            (root / "A.PDF").touch()
            env = dict(os.environ, TMPDIR=directory, TEMP=directory, TMP=directory,
                       CODEX_THREAD_ID="loader-test")

            def load(*flags, request="改写引言", cwd=work):
                result = subprocess.run([sys.executable, str(LOADER_PATH), "--skill", "manuscript-writing",
                    "--select", "axes.task.local-edit", "--project-root", str(root),
                    "--author-request", request, *flags], cwd=cwd, env=env,
                    capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            for mode in (["--describe"], ["--list-selectors"], ["--plan", "--context-id", "test"]):
                self.assertNotIn('"project_pdf_names"', load(*mode))
            first = load()
            self.assertIn("literature-support.md", first)
            self.assertIn('"project_pdf_names"', first)
            self.assertEqual(json.loads(first.splitlines()[-1]), {"project_pdf_names": ["A.PDF", "附文.pdf"]})
            self.assertNotIn("PRIVATE CONTENT", first)
            self.assertNotIn('"project_pdf_names"', load(request="  改写引言  ", cwd=root))
            self.assertIn('"project_pdf_names"', load(request="改写讨论"))

    def test_narrow_unlabelled_and_repeat_loads_never_list_a_directory(self):
        loader = import_loader()
        with tempfile.TemporaryDirectory() as directory, patch.object(tempfile, "tempdir", directory):
            root = Path(directory).resolve() / "paper"
            root.mkdir()
            (root / "available.pdf").touch()

            def deliver(task, *flags):
                args = loader.build_parser().parse_args(["--skill", "manuscript-writing", "--project-root",
                    str(root), "--select", "axes.task." + task, *flags])
                return loader._delivery_scope(args)

            request = ["--author-request", "改写摘要"]
            with patch.object(os, "scandir", side_effect=AssertionError("unexpected directory read")):
                self.assertNotIn("language_entry", deliver("confirmed-polish", "--language-only-request", "想改一下"))
                self.assertIn("language_entry", deliver("translation", *request, "--language-only-request", "仅翻译"))
                self.assertEqual(deliver("section-rewrite"), {})
                self.assertEqual(deliver("local-edit", "--author-request", "  "), {})
            self.assertEqual(deliver("full-manuscript", *request), {"project_pdf_names": ["available.pdf"]})
            with patch.object(os, "scandir", side_effect=AssertionError("repeated directory read")):
                self.assertEqual(deliver("local-edit", *request), {})
            _, path = loader._scope_store(root)
            self.assertNotIn(b"available.pdf", path.read_bytes())

    def test_scope_store_identifies_the_existing_scoped_database(self):
        loader = import_loader()
        with tempfile.TemporaryDirectory() as directory, patch.object(tempfile, "tempdir", directory):
            root = Path(directory) / "paper"
            context, path = loader._scope_store(root)
            self.assertFalse(path.exists())
            self.assertEqual(len(context), 64)
            self.assertNotEqual(loader._scope_store(root.parent)[0], context)
            loader._ordinary_scope(root, "改写摘要", register=True)
            self.assertTrue(path.is_file())
            self.assertTrue(loader._ordinary_scope(root, "改写摘要"))

    def test_pdf_listing_is_bounded_and_excludes_broad_roots(self):
        loader = import_loader()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for index in range(20):
                (root / f"paper{index}.pdf").touch()
            with patch.object(Path, "open", side_effect=AssertionError("opened a PDF")):
                self.assertEqual(len(loader.project_pdf_names(root)), 8)
            with patch.object(os, "scandir", side_effect=AssertionError("unrelated directory read")):
                for blocked in (Path.home(), Path(root.anchor), PLUGIN_ROOT, PLUGIN_ROOT / "skills"):
                    self.assertEqual(loader.project_pdf_names(blocked), [])
            with patch.object(os, "scandir", side_effect=PermissionError):
                self.assertEqual(loader.project_pdf_names(root), [])
            unrelated = Mock()
            unrelated.name = "notes.txt"
            with patch.object(os, "scandir") as scan:
                entries = iter([unrelated] * 129)
                scan.return_value.__enter__.return_value = entries
                self.assertEqual(loader.project_pdf_names(root), [])
                self.assertIs(next(entries), unrelated)

    def test_pdf_listing_does_not_follow_file_or_directory_symlinks(self):
        loader = import_loader()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            link = Mock()
            link.name = "alias.pdf"
            link.is_file.side_effect = lambda *, follow_symlinks=True: follow_symlinks
            with patch.object(os, "scandir") as scan:
                scan.return_value.__enter__.return_value = [link]
                self.assertEqual(loader.project_pdf_names(root), [])
                link.is_file.assert_called_once_with(follow_symlinks=False)
                with patch.object(Path, "is_symlink", return_value=True):
                    self.assertEqual(loader.project_pdf_names(root), [])
                scan.assert_called_once_with(root)

    def test_task_loads_reuse_declared_groups_and_normal_path_and_budget_checks(self):
        loader = import_loader()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skill = root / "skills/example"
            skill.mkdir(parents=True)
            (skill / "guide.md").write_text("guide", encoding="utf-8")
            args = dict(plugin_root=root, skill="example", selectors=["axes.task.x"])
            manifest = {"skill": "example", "always_load": [],
                        "axes": {"task": {"x": [], "other": []}},
                        "conditional_loads": {"context": ["./guide.md"]},
                        "task_loads": {"x": "context"}}
            def save():
                (skill / "manifest.yaml").write_text(json.dumps(manifest), encoding="utf-8")

            save()
            self.assertEqual(loader.load_skill_resources(**args).total_chars, 5)
            self.assertEqual(loader.load_skill_resources(**dict(args, selectors=["axes.task.other"])).total_chars, 0)
            with self.assertRaises(loader.ResourceBudgetError):
                loader.load_skill_resources(**args, max_chars=4)
            manifest["conditional_loads"]["context"] = ["../../../outside.md"]
            save()
            with self.assertRaisesRegex(loader.ResourceResolutionError, "escapes plugin root"):
                loader.load_skill_resources(**args)
            manifest["task_loads"]["x"] = "unknown"
            save()
            with self.assertRaisesRegex(loader.ResourceResolutionError, "conditional_loads.unknown"):
                loader.load_skill_resources(**args)
            for invalid in ([], {"x": ["context"]}, {"typo": "context"}):
                with self.subTest(task_loads=invalid):
                    manifest["task_loads"] = invalid
                    save()
                    with self.assertRaises(loader.ResourceResolutionError):
                        loader.load_skill_resources(**args)

    def test_entrypoint_guard_recognizes_bare_relative_markdown_links(self) -> None:
        self.assertIsNotNone(
            DIRECT_MARKDOWN_RESOURCE_LINK.search(
                "Read [rules](static/core/routing-principles.md)."
            )
        )
        self.assertIsNone(
            DIRECT_MARKDOWN_RESOURCE_LINK.search(
                "Use [loader](../../scripts/load_skill_resources.py)."
            )
        )

    def test_skill_entrypoints_use_only_the_deterministic_loader_for_resources(self) -> None:
        for skill in IMPLEMENTED_SKILLS:
            entry = PLUGIN_ROOT / "skills" / skill / "SKILL.md"
            text = entry.read_text(encoding="utf-8")
            self.assertIn("../../scripts/load_skill_resources.py", text, skill)
            self.assertIn(f"--skill {skill}", text, skill)
            self.assertIsNone(DIRECT_MARKDOWN_RESOURCE_LINK.search(text), skill)

    def test_cli_loads_exact_groups_from_an_arbitrary_chinese_working_directory(self) -> None:
        self.assertTrue(LOADER_PATH.is_file(), LOADER_PATH)
        with tempfile.TemporaryDirectory() as temp_dir:
            cwd = Path(temp_dir) / "任意论文目录"
            cwd.mkdir()
            completed = subprocess.run(
                [
                    sys.executable,
                    str(LOADER_PATH),
                    "--skill",
                    "psychology-paper",
                    "--select",
                    "conditional_loads.project_mode",
                ],
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("routing-principles.md", completed.stdout)
        self.assertIn("authorization.md", completed.stdout)
        self.assertIn("project-mode.md", completed.stdout)
        self.assertNotIn("error-recovery.md", completed.stdout)
        self.assertNotIn("task-routing.md", completed.stdout)

    def test_loader_reads_only_manifest_selected_resources_without_traversal(self) -> None:
        loader = import_loader()
        with patch.object(Path, "rglob", side_effect=AssertionError("recursive traversal used")), patch.object(
            Path, "glob", side_effect=AssertionError("directory glob used")
        ):
            result = loader.load_skill_resources(
                skill="manuscript-writing",
                selectors=["axes.section.discussion"],
                max_chars=RESOURCE_BUDGET,
            )

        names = [resource.relative_path for resource in result.resources]
        self.assertIn("static/fragments/sections/discussion.md", names)
        self.assertNotIn("static/fragments/sections/introduction.md", names)
        self.assertNotIn("static/fragments/sections/results.md", names)

    def test_unknown_selector_fails_without_fuzzy_matching(self) -> None:
        loader = import_loader()
        with self.assertRaisesRegex(loader.ResourceResolutionError, "unknown resource selector"):
            loader.load_skill_resources(
                skill="psychology-paper",
                selectors=["conditional_loads.discussion"],
                max_chars=RESOURCE_BUDGET,
            )

    def test_missing_declared_resource_is_a_bounded_integrity_failure(self) -> None:
        loader = import_loader()
        with tempfile.TemporaryDirectory() as temp_dir:
            plugin_root = Path(temp_dir)
            skill_root = plugin_root / "skills" / "example-skill"
            skill_root.mkdir(parents=True)
            (skill_root / "manifest.yaml").write_text(
                json.dumps(
                    {
                        "schema": "psychology-paper-skill-manifest",
                        "version": 1,
                        "skill": "example-skill",
                        "always_load": ["./static/core/missing.md"],
                    }
                ),
                encoding="utf-8",
            )
            unrelated = plugin_root / "somewhere-else" / "missing.md"
            unrelated.parent.mkdir()
            unrelated.write_text("wrong fallback", encoding="utf-8")

            with patch.object(Path, "rglob", side_effect=AssertionError("recursive traversal used")), patch.object(
                Path, "glob", side_effect=AssertionError("directory glob used")
            ), patch.object(os, "scandir", side_effect=AssertionError("skill recovery scanned a directory")):
                with self.assertRaisesRegex(
                    loader.ResourceResolutionError,
                    r"declared resource is missing.*static/core/missing\.md",
                ):
                    loader.load_skill_resources(
                        skill="example-skill",
                        selectors=[],
                        max_chars=RESOURCE_BUDGET,
                        plugin_root=plugin_root,
                    )

    def test_character_budget_blocks_output_before_large_context_is_returned(self) -> None:
        loader = import_loader()
        with tempfile.TemporaryDirectory() as temp_dir:
            plugin_root = Path(temp_dir)
            skill_root = plugin_root / "skills" / "example-skill"
            resource = skill_root / "static" / "core" / "large.md"
            resource.parent.mkdir(parents=True)
            resource.write_text("x" * 101, encoding="utf-8")
            (skill_root / "manifest.yaml").write_text(
                json.dumps(
                    {
                        "schema": "psychology-paper-skill-manifest",
                        "version": 1,
                        "skill": "example-skill",
                        "always_load": ["./static/core/large.md"],
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(loader.ResourceBudgetError, "101.*100"):
                loader.load_skill_resources(
                    skill="example-skill",
                    selectors=[],
                    max_chars=100,
                    plugin_root=plugin_root,
                )

    def test_theory_resources_are_opt_in_and_shared_across_modules(self) -> None:
        loader = import_loader()
        expected = (PLUGIN_ROOT / 'skills/.shared/references/theory-reasoning.md').resolve()
        for skill, baseline in [('journal-fit-style', 1222), ('evidence-audit', 4664), ('manuscript-writing', 7220)]:
            with self.subTest(skill=skill):
                base = loader.load_skill_resources(skill=skill, selectors=[])
                self.assertLessEqual(base.total_chars, baseline)
                self.assertFalse(any('theory-reasoning' in r.relative_path for r in base.resources))
                loaded = loader.load_skill_resources(skill=skill, selectors=['shared_loads.theory_reasoning'])
                added = [r for r in loaded.resources if r not in base.resources]
                self.assertEqual(len(added), 1)
                self.assertEqual((PLUGIN_ROOT / 'skills' / skill / added[0].relative_path).resolve(), expected)
                self.assertLessEqual(len(added[0].content), 9000)

    def test_theory_examples_can_be_selected_separately_without_implicit_chain(self) -> None:
        loader = import_loader()
        for skill in ('journal-fit-style', 'evidence-audit', 'manuscript-writing'):
            with self.subTest(skill=skill):
                examples = loader.load_skill_resources(skill=skill, selectors=['shared_loads.theory_examples'])
                names = [Path(r.relative_path).name for r in examples.resources]
                self.assertIn('theory-reasoning-examples.md', names)
                self.assertNotIn('theory-reasoning.md', names)
                self.assertFalse(any('external-evidence' in n or 'literature-support' in n for n in names))
                combined = loader.load_skill_resources(skill=skill, selectors=[
                    'shared_loads.theory_reasoning', 'shared_loads.theory_examples',
                    'shared_loads.theory_reasoning'])
                paths = [(PLUGIN_ROOT / 'skills' / skill / r.relative_path).resolve() for r in combined.resources]
                self.assertEqual(len(paths), len(set(paths)))
                self.assertLessEqual(combined.total_chars, RESOURCE_BUDGET)

    def test_source_based_writing_and_planning_reuse_verification_guidance(self) -> None:
        loader = import_loader()
        expected = (PLUGIN_ROOT / 'skills/evidence-audit/references/external-evidence.md').resolve()
        for skill, selector in [('manuscript-writing', 'conditional_loads.literature_support'),
                                ('journal-fit-style', 'conditional_loads.contribution_planning'),
                                ('evidence-audit', 'conditional_loads.external_evidence')]:
            with self.subTest(skill=skill):
                selected = loader.load_skill_resources(skill=skill, selectors=[selector])
                paths = [(PLUGIN_ROOT / 'skills' / skill / r.relative_path).resolve() for r in selected.resources]
                self.assertEqual(paths.count(expected), 1)
                base = loader.load_skill_resources(skill=skill, selectors=[])
                self.assertFalse(any(Path(r.relative_path).name == 'external-evidence.md' for r in base.resources))

    def test_resource_cannot_escape_the_plugin_root(self) -> None:
        loader = import_loader()
        with tempfile.TemporaryDirectory() as temp_dir:
            plugin_root = Path(temp_dir) / "plugin"
            skill_root = plugin_root / "skills" / "example-skill"
            skill_root.mkdir(parents=True)
            outside = plugin_root.parent / "outside.md"
            outside.write_text("outside", encoding="utf-8")
            (skill_root / "manifest.yaml").write_text(
                json.dumps(
                    {
                        "schema": "psychology-paper-skill-manifest",
                        "version": 1,
                        "skill": "example-skill",
                        "always_load": ["../../../outside.md"],
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(loader.ResourceResolutionError, "escapes plugin root"):
                loader.load_skill_resources(
                    skill="example-skill",
                    selectors=[],
                    max_chars=RESOURCE_BUDGET,
                    plugin_root=plugin_root,
                )


if __name__ == "__main__":
    unittest.main()
