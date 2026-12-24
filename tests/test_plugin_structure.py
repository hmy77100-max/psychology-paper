import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
IMPLEMENTED_SKILLS = [
    "psychology-paper",
    "journal-fit-style",
    "evidence-audit",
    "manuscript-writing",
    "analysis-adapter",
]
PLAN = PLUGIN_ROOT / "docs" / "superpowers" / "plans" / "2026-09-11-psychology-paper-stage-1a.md"


def referenced_paths(value: object) -> list[str]:
    if isinstance(value, str) and value.startswith(("./", "../")):
        return [value]
    if isinstance(value, list):
        return [item for child in value for item in referenced_paths(child)]
    if isinstance(value, dict):
        return [item for child in value.values() for item in referenced_paths(child)]
    return []


class PluginStructureTests(unittest.TestCase):
    def test_writing_discovery_covers_pasted_paragraphs_without_a_project(self) -> None:
        folder = PLUGIN_ROOT / "skills" / "manuscript-writing"
        front, body = (folder / "SKILL.md").read_text(encoding="utf-8").split("---\n")[1:3]
        brief = re.search(r"^description: (.+)$", front, re.MULTILINE).group(1)
        # Discovery happens before the body is read. Keep the common intent first.
        self.assertRegex(brief[:80], r"改.{0,10}论文.{0,6}段落")
        self.assertRegex(brief[:110].lower(), r"revis\w*.*paragraph")
        self.assertIn("pasted", brief.lower())
        self.assertIn("read-only", brief.lower())
        self.assertNotIn("after the task scope, authoritative source, and evidence ceiling are known", body)
        self.assertIn("axes.task.local-edit", body)
        self.assertIn("axes.task.confirmed-polish", body)
        self.assertIn("source_text", body)

    def test_discovery_metadata_preserves_implicit_and_explicit_entry(self) -> None:
        interface = (PLUGIN_ROOT / "skills/manuscript-writing/agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: true", interface)
        self.assertIn("$manuscript-writing", interface)
        self.assertRegex(interface, r"short_description: .*paragraph")
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("codex --disable omit_skill_descriptions", readme)
        self.assertIn("codex features list", readme)

    def test_claude_wrapper_reuses_the_same_skill_tree_with_minimal_metadata(self) -> None:
        manifest = json.loads(
            (PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        codex = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        fields = {"name", "version", "description", "author", "repository", "license"}
        self.assertEqual(set(manifest), fields)
        for field in fields:
            self.assertEqual(manifest[field], codex[field], field)
        # Claude Code discovers the existing root skills/ by default.
        self.assertFalse((PLUGIN_ROOT / ".claude-plugin" / "skills").exists())
        for name in IMPLEMENTED_SKILLS:
            self.assertTrue((PLUGIN_ROOT / "skills" / name / "SKILL.md").is_file())

    def test_marketplace_description_and_author_manual_example(self):
        marketplace = json.loads((PLUGIN_ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        plugin = json.loads((PLUGIN_ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["plugins"][0]["name"], plugin["name"])
        self.assertEqual(marketplace["plugins"][0]["source"], "./")
        self.assertTrue(marketplace.get("description", "").strip())
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^## (.+)$", readme, re.M)[:3],
                         ["它能帮你做什么", "第一次怎么用", "作者使用手册"])
        self.assertEqual(readme.split("## ", 1)[0].strip(), "# Psychology Paper\n\n" + marketplace["description"])
        manual = readme.split("## 作者使用手册", 1)[1].split("\n## ", 1)[0]
        for part in ("把三篇文献写成一段有重点的综述", "原稿示意", "改稿候选", "为什么这样改"):
            self.assertIn(part, manual)
        self.assertEqual(readme.count("为什么这样改"), 1)
        self.assertNotIn("怎么接着用，边界在哪里", readme)

    def test_readme_distinguishes_claude_loadability_from_business_evaluation(self) -> None:
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("claude plugin validate . --strict", readme)
        self.assertIn('claude --plugin-dir "."', readme)
        self.assertIn("Claude Code business-effect evaluation is deferred", readme)

    def test_plugin_icons_resolve_to_bundled_images(self) -> None:
        manifest = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        for field in ("logo", "composerIcon"):
            with self.subTest(field=field):
                raw_path = manifest["interface"].get(field, "")
                self.assertTrue(raw_path.startswith("./"), f"{field}: expected plugin-local path")
                image_path = (PLUGIN_ROOT / raw_path).resolve()
                self.assertTrue(image_path.is_relative_to(PLUGIN_ROOT.resolve()), field)
                self.assertTrue(image_path.is_file(), image_path)
                self.assertIn(image_path.suffix.lower(), (".png", ".svg"))
                if image_path.suffix.lower() == ".png":
                    self.assertTrue(image_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                else:
                    self.assertEqual(ET.parse(image_path).getroot().tag, "{http://www.w3.org/2000/svg}svg")

    def test_plugin_manifest_declares_stage_1a_skill_root(self) -> None:
        manifest_path = PLUGIN_ROOT / ".codex-plugin" / "plugin.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "psychology-paper")
        self.assertEqual(manifest["version"], "0.10.0")
        self.assertEqual(manifest["skills"], "./skills/")
        self.assertNotIn("apps", manifest)
        self.assertNotIn("mcpServers", manifest)
        self.assertNotIn("hooks", manifest)

    def test_stage_2_analysis_keeps_other_deferred_modules_closed(self) -> None:
        forbidden = [
            "document-patcher",
            "literature-map",
            "review-revision",
            "submission-check",
        ]
        for name in forbidden:
            self.assertFalse((PLUGIN_ROOT / "skills" / name).exists(), name)

    def test_implemented_skills_have_valid_entry_files(self) -> None:
        for name in IMPLEMENTED_SKILLS:
            skill_dir = PLUGIN_ROOT / "skills" / name
            skill_path = skill_dir / "SKILL.md"
            manifest_path = skill_dir / "manifest.yaml"
            agent_path = skill_dir / "agents" / "openai.yaml"
            self.assertTrue(skill_path.is_file(), skill_path)
            self.assertTrue(manifest_path.is_file(), manifest_path)
            self.assertTrue(agent_path.is_file(), agent_path)
            text = skill_path.read_text(encoding="utf-8")
            frontmatter = re.search(r"\A---\n(.*?)\n---", text, re.DOTALL)
            self.assertIsNotNone(frontmatter, skill_path)
            self.assertIn(f"name: {name}", frontmatter.group(1))
            description = re.search(r"^description:\s*(.+)$", frontmatter.group(1), re.MULTILINE)
            self.assertIsNotNone(description, skill_path)
            self.assertGreaterEqual(len(description.group(1).strip()), 40)

    def test_manifest_paths_resolve(self) -> None:
        for name in IMPLEMENTED_SKILLS:
            skill_dir = PLUGIN_ROOT / "skills" / name
            manifest_path = skill_dir / "manifest.yaml"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["skill"], name)
            for raw_path in referenced_paths(manifest):
                resolved = (skill_dir / raw_path).resolve()
                self.assertTrue(resolved.is_file(), f"{manifest_path}: {raw_path}")

    def test_exact_current_skill_set_exists(self) -> None:
        observed = sorted(
            path.name
            for path in (PLUGIN_ROOT / "skills").iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )
        self.assertEqual(observed, sorted(IMPLEMENTED_SKILLS))

    def test_shared_resources_use_plugin_ignored_directory(self) -> None:
        self.assertTrue((PLUGIN_ROOT / "skills" / ".shared").is_dir())
        self.assertFalse((PLUGIN_ROOT / "skills" / "_shared").exists())

    def test_all_skill_markdown_is_reachable_and_links_resolve(self) -> None:
        production = set((PLUGIN_ROOT / "skills").rglob("*.md"))
        reachable: set[Path] = set()
        queue: list[Path] = []
        for name in IMPLEMENTED_SKILLS:
            skill_dir = PLUGIN_ROOT / "skills" / name
            queue.append(skill_dir / "SKILL.md")
            manifest = json.loads((skill_dir / "manifest.yaml").read_text(encoding="utf-8"))
            queue.extend((skill_dir / raw).resolve() for raw in referenced_paths(manifest))

        link_pattern = re.compile(r"\[[^\]]+\]\(([^)#]+\.md)(?:#[^)]+)?\)")
        while queue:
            path = queue.pop().resolve()
            if path in reachable:
                continue
            self.assertTrue(path.is_file(), path)
            reachable.add(path)
            for raw in link_pattern.findall(path.read_text(encoding="utf-8")):
                linked = (path.parent / raw).resolve()
                self.assertTrue(linked.is_file(), f"{path}: {raw}")
                queue.append(linked)

        self.assertEqual(production - reachable, set())

    def test_stage_1a_documentation_and_license_exist(self) -> None:
        self.assertTrue((PLUGIN_ROOT / "README.md").is_file())
        self.assertTrue((PLUGIN_ROOT / "LICENSE").is_file())

    def test_generated_python_cache_is_ignored(self) -> None:
        patterns = (PLUGIN_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("__pycache__/", patterns)
        self.assertIn("*.py[cod]", patterns)

    def test_readme_uses_real_project_tool_arguments(self) -> None:
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("init_project.py --project-root", readme)
        self.assertIn("--manuscript", readme)
        self.assertIn("validate_project.py --project-root", readme)
        self.assertNotIn("init_project.py --root", readme)
        self.assertNotIn("validate_project.py --root", readme)

    def test_readme_exposes_stage_2_analysis_without_claiming_manuscript_writes(self) -> None:
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("analysis-adapter", readme)
        self.assertIn("analysis_preflight.py", readme)
        self.assertIn("analysis_registry.py", readme)
        self.assertIn("does not modify source data or manuscript files", readme)
        self.assertNotIn("It does not write into a manuscript, recalculate data", readme)

    def test_publishable_docs_do_not_expose_a_local_windows_profile(self) -> None:
        local_profile_prefix = "C:" + "\\Users"
        for path in [PLUGIN_ROOT / "README.md", PLAN]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(local_profile_prefix, text, path)

    def test_public_repository_metadata_is_consistent(self) -> None:
        repository_url = "https://github.com/hmy77100-max/psychology-paper"
        manifest = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(manifest.get("repository"), repository_url)
        self.assertIn(f"git clone {repository_url}.git", readme)

    def test_readme_documents_only_the_approved_distribution_modes(self) -> None:
        readme = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("private GitHub repository", readme)
        self.assertIn("public GitHub repository", readme)
        self.assertIn("another computer with Codex", readme)
        self.assertIn("codex plugin marketplace add", readme)
        self.assertIn("codex plugin add psychology-paper@", readme)
        self.assertNotIn("standalone application", readme)
        self.assertNotIn("hosted web service", readme)

    def test_windows_official_validation_commands_force_utf8(self) -> None:
        lines = PLAN.read_text(encoding="utf-8").splitlines()
        commands = [
            line.strip()
            for line in lines
            if line.strip().startswith("python ")
            and ("quick_validate.py" in line or "validate_plugin.py" in line)
        ]
        self.assertGreaterEqual(len(commands), 5)
        for command in commands:
            self.assertTrue(command.startswith("python -X utf8 "), command)

    def test_plan_validates_standalone_plugin_from_repository_root(self) -> None:
        commands = [
            line.strip()
            for line in PLAN.read_text(encoding="utf-8").splitlines()
            if line.strip().startswith("python ") and "validate_plugin.py" in line
        ]
        self.assertGreaterEqual(len(commands), 2)
        for command in commands:
            self.assertTrue(command.endswith('"."'), command)

    def test_plan_hygiene_scan_starts_at_repository_root(self) -> None:
        plan = PLAN.read_text(encoding="utf-8")
        self.assertIn("Path('.').rglob('*')", plan)
        self.assertNotIn("Path('psychology-paper').rglob('*')", plan)

    def test_plan_keeps_skill_and_test_paths_intact(self) -> None:
        plan = PLAN.read_text(encoding="utf-8")
        self.assertIn("./skills/psychology-paper/", plan)
        self.assertIn("test_shared_contracts.py", plan)
        self.assertNotIn("skills/./", plan)
        self.assertNotIn("test.shared_contracts.py", plan)


if __name__ == "__main__":
    unittest.main()
