import unittest
from pathlib import Path


class CoreWithoutAdaptersTest(unittest.TestCase):
    def test_core_has_no_docker_or_network_dependency(self) -> None:
        root = Path(__file__).parents[1]
        for path in (root / "doc_harness").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("subprocess", text, path)
            self.assertNotIn("urllib.request", text, path)
            self.assertNotIn("docker", text.lower(), path)


if __name__ == "__main__":
    unittest.main()
