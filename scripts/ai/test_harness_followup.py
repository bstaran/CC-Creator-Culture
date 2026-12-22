"""리뷰에서 확인한 원격 커밋 불일치, 공유 스택 정리, 재발 이슈 사례."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


class FollowupTest(unittest.TestCase):
    def test_preflightPreservesRunningStack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy(HERE / "stack-smoke.sh", root)
            for name in ("stack-up", "stack-down"):
                script = root / (name + ".sh")
                script.write_text("#!/bin/sh\necho " + name + "\nexit 2\n")
                script.chmod(0o755)
            proc = subprocess.run(["bash", "stack-smoke.sh"], cwd=root, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout.strip(), "stack-up")

    def test_closedIssueDoesNotHideRecurrence(self):
        register = runpy.run_path(str(HERE / "weekly-register.py"))["register"]
        title = "fix(order): 주문 중복"
        item = "- [x] **S1** `" + title + "`"
        issue = dict(number=26, body="### 이슈 후보\n" + item + "\n" + item.replace("S1", "S2"))
        existing = [dict(number=1, title=title, state="closed")]
        created = []

        def create(title, body, labels):
            created.append(title)
            return 2

        self.assertIn("S1 → #2", register(issue, existing, create))
        self.assertEqual(created, [title])
        existing = [dict(number=3, title=title, state="open"),
                    dict(number=4, title=title, state="closed", body="<!-- weekly:26:S1 -->")]
        result = register(issue, existing, create)
        self.assertIn("S1 → #4", result)
        self.assertIn("S2 → #3", result)
        self.assertEqual(created, [title])

    def test_requirePushedChecksPublishedCommit(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 이 테스트의 origin은 임시 로컬 저장소다.
            base = Path(tmp) / "source"
            repo = Path(tmp) / "work"
            def git(cwd, *args):
                return subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=t@example.org",
                                       "-c", "commit.gpgsign=false", *args], cwd=cwd, capture_output=True,
                                      check=True, text=True).stdout.strip()

            def check(*args):
                return subprocess.run([sys.executable, str(HERE / "doc-review.py"), *args],
                                      cwd=repo, capture_output=True, text=True).returncode

            git(tmp, "init", "-qb", "dev", str(base))
            git(base, "commit", "--allow-empty", "-m", "base")
            git(base, "switch", "-c", "fix/demo")
            git(base, "commit", "--allow-empty", "-m", "initial")
            git(tmp, "clone", str(base), str(repo))
            args = ("--check-pr", "--require-pushed")
            self.assertEqual(check("--record-review", git(repo, "rev-parse", "HEAD")), 0)
            self.assertEqual(check(*args), 0)
            git(repo, "commit", "--allow-empty", "-m", "not published")
            self.assertEqual(check("--record-review", git(repo, "rev-parse", "HEAD")), 0)
            self.assertEqual(check("--check-pr"), 0)
            self.assertNotEqual(check(*args), 0)
            self.assertNotEqual(check(*args, "--head", "fix/demo"), 0)


if __name__ == "__main__":
    unittest.main()
