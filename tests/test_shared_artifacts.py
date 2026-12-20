from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

from doc_harness.tasks import SUPPORTED_TYPES


class SharedArtifactsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).parents[1]

    def test_harness_is_in_repository_root(self) -> None:
        self.assertFalse((self.root / "docs-harness").exists())
        self.assertTrue((self.root / "doc_harness/cli.py").is_file())
        self.assertTrue((self.root / "pyproject.toml").is_file())

    def test_default_workflow_references_only_existing_shared_rules(self) -> None:
        with (self.root / "harness.toml").open("rb") as stream:
            harness = tomllib.load(stream)
        workflow_path = self.root / harness["default_workflow"]
        self.assertTrue(workflow_path.is_file())
        with workflow_path.open("rb") as stream:
            workflow = tomllib.load(stream)
        for key in ("contract", "configuration", "style", "evidence", "terminology", "document_types"):
            self.assertTrue((self.root / workflow[key]).is_file(), workflow[key])
        self.assertEqual(set(SUPPORTED_TYPES), set(workflow["prompts"]))
        for prompt in workflow["prompts"].values():
            self.assertTrue((self.root / prompt).is_file(), prompt)
        self.assertEqual(["new", "work", "check", "diff", "finalize"], workflow["lifecycle"])

    def test_shared_skill_is_generic_and_has_frontmatter(self) -> None:
        text = (self.root / "skills/docs-harness/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: docs-harness\ndescription: "))
        self.assertIn("\n---\n", text)
        self.assertIn("local/workflow.toml", text)
        self.assertNotIn("/opt/data", text)
        self.assertNotIn("/workspace/inbox", text)

    def test_local_artifacts_are_excluded_from_git(self) -> None:
        ignores = (self.root / ".gitignore").read_text(encoding="utf-8").splitlines()
        for pattern in ("/tasks/*", "!/tasks/.gitkeep", "/local/", "/data/", "/adapters/hermes/inbox/*", "/adapters/hermes/config.yaml"):
            self.assertIn(pattern, ignores)
        self.assertEqual([], [path for path in (self.root / "tasks").iterdir() if path.name != ".gitkeep"])


if __name__ == "__main__":
    unittest.main()
