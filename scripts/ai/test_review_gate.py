"""임시 저장소에서 리뷰와 PR 준비 단계를 검증한다."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
docs = runpy.run_path(str(HERE / "doc-review.py"))
code = runpy.run_path(str(HERE / "code-review.py"))


class ReviewGateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.git("init", "-qb", "dev")
        self.commit("base")
        self.git("switch", "-qc", "fix/sample")
        Path("test.py").touch()
        self.commit("test")

    def git(self, *args):
        return subprocess.run(["git", *args], text=True, capture_output=True, check=True).stdout.strip()

    def commit(self, name):
        self.git("add", ".")
        self.git("-c", "user.name=test", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
                 "commit", "--allow-empty", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def test_koreanAndSpacedNamesRequireRecords(self):
        doc = "한글 문서.md"
        Path(doc).write_text("내용")
        self.assertIn(doc, docs["changed_docs"]("dev"))
        self.commit("docs")
        self.assertEqual(docs["check_pr"]("dev", "HEAD", None), 1)
        docs["record"]([(doc, Path(doc).read_bytes(), "reviewed", "test")])
        self.assertEqual(docs["check_pr"]("dev", "HEAD", None), 0)

    def test_missingBaseCannotLookLikeEmptyDiff(self):
        self.assertNotEqual(docs["check_pr"]("unknown", "HEAD", None), 0)

    def test_playbookIsAnAgentInstruction(self):
        self.assertFalse(docs["is_target"]("docs/ai-system/playbooks/group-a.md"))

    def test_uncommittedFilesBlockLocalReview(self):
        for path in ("new.py", "test.py"):
            with self.subTest(path=path):
                Path(path).write_text("changed")
                with self.assertRaises(RuntimeError):
                    code["prepare"](SimpleNamespace(pr=None, base="dev"))
                self.commit("change")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / "doc-review.py"), *args], capture_output=True,
                              text=True).returncode

    def test_reviewMustMatchHeadAndCompileStatus(self):
        check = ("--check-pr",)
        sha = self.git("rev-parse", "HEAD")
        self.assertNotEqual(self.cli(*check), 0)
        self.assertEqual(self.cli("--record-review", sha), 0)
        self.assertEqual(self.cli(*check), 0)
        marker = Path(".git/ai-verify-unresolved")
        marker.touch()
        self.assertNotEqual(self.cli(*check), 0)
        marker.unlink()
        Path("implementation.py").touch()
        self.assertNotEqual(self.cli(*check), 0)
        self.commit("impl")
        self.assertNotEqual(self.cli("--record-review", sha), 0)
        self.assertNotEqual(self.cli(*check), 0)
        self.assertNotEqual(self.cli("--check-pr", "--head", sha), 0)


if __name__ == "__main__":
    unittest.main()
