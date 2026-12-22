"""실제 이슈를 작성하지 않고 주간 등록의 요청 권한과 선택 범위를 확인한다."""
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

SCRIPT = Path(__file__).with_name("weekly-register.py")
BODY = """### 이슈 후보
- [x] **S1** `fix(order): 주문 배치 수정` (버그 수정)
  - 근거: order
- [ ] **S2** `refactor(product): 보류 항목`
- [X] **S3** `refactor(product): 상품 정리`
### 기타
- [x] **S4** `fix(order): 범위 밖`
"""


class WeeklyRegistrationTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.exists(), "주간 리포트 전용 등록 경로가 필요하다")
        self.reg = runpy.run_path(str(SCRIPT))
        self.issue = dict(number=26, user=dict(login="github-actions[bot]", type="Bot"),
                          labels=[dict(name="report: weekly")], title="[주간 리포트] 2026-12-14", body=BODY)
        self.comment = dict(author_association="OWNER", body="@claude 체크한 항목을 이슈로 등록해")

    def test_trustRequiresMemberAndBotReport(self):
        allowed = self.reg["allowed"]
        self.assertTrue(allowed(self.issue, self.comment))
        for change in (dict(user=dict(login="other", type="Bot")), dict(labels=[]), dict(pull_request={}),
                       dict(title="다른 이슈")):
            self.assertFalse(allowed(dict(self.issue, **change), self.comment))
        for change in (dict(author_association="NONE"), dict(body="@claude 진행해")):
            self.assertFalse(allowed(self.issue, dict(self.comment, **change)))

    def test_registerOnlySelectedAndDoNotDuplicate(self):
        created = []
        existing = []
        def create(title, body, labels):
            created.append((title, body, labels))
            existing.append(dict(number=len(created), body=body, title=title))
            return len(created)

        register = self.reg["register"]
        first = register(self.issue, existing, create)
        self.assertIn("S1 → #1", first)
        self.assertIn("S3 → #2", first)
        self.assertEqual(len(created), 2)
        self.assertNotIn("보류 항목", created[0][1])
        self.assertIn("근거", created[0][1])
        self.assertIn("type: bug", created[0][2])
        self.assertIn("type: refactor", created[1][2])
        self.assertIn("source: scan", created[1][2])
        register(self.issue, existing, create)
        self.assertEqual(len(created), 2)

    def test_noChecksAndInvalidSelection(self):
        def unexpected(*args):
            self.fail("등록 대상 없음")
        self.reg["register"](dict(self.issue, body="### 이슈 후보\n- [ ] **S1** `fix(x): test`"), [], unexpected)
        with self.assertRaises(ValueError):
            self.reg["register"](dict(self.issue, body=BODY.replace("**S3**", "**S1**")), [], unexpected)

    def runMain(self, issues):
        """GitHub API를 흉내 내 main()을 실행하고 (만든 이슈 제목, 리포트 댓글)을 돌려준다."""
        report = dict(self.issue, state="open")
        created = []
        comments = []

        def api(path, data=None):
            url = urlsplit(path)
            if data is not None:
                if url.path == "issues":
                    created.append(data["title"])
                    return dict(number=100 + len(created))
                comments.append(data["body"])
                return {}
            if url.path == "issues/26":
                return report
            query = parse_qs(url.query)
            wanted = set(",".join(query.get("labels", [])).split(",")) - {""}
            found = [item for item in issues if wanted <= {label["name"] for label in item["labels"]}]
            size, page = int(query["per_page"][0]), int(query["page"][0])
            return found[(page - 1) * size:page * size]

        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "event.json"
            event.write_text(json.dumps(dict(issue=report, comment=self.comment)), encoding="utf-8")
            with mock.patch.dict(self.reg["main"].__globals__, api=api), \
                    mock.patch.dict(os.environ, GITHUB_EVENT_PATH=str(event)):
                self.reg["main"]()
        return created, comments[0]

    @staticmethod
    def existing(number, login="github-actions[bot]", kind="Bot", association="NONE", **change):
        return dict(dict(number=number, title="다른 제목", state="open", body="", labels=[],
                         user=dict(login=login, type=kind), author_association=association), **change)

    def test_removedLabelDoesNotDuplicate(self):
        others = [self.existing(1000 + n) for n in range(100)]
        marked = self.existing(40, body="<!-- weekly:26:S1 -->", state="closed")
        same_title = self.existing(41, login="owner", kind="User", association="OWNER",
                                   title="refactor(product): 상품 정리")
        created, comment = self.runMain(others + [marked, same_title])
        self.assertEqual(created, [])
        self.assertIn("S1 → #40", comment)
        self.assertIn("S3 → #41", comment)

    def test_outsiderIssueDoesNotBlockRegistration(self):
        outsider = dict(login="someone", kind="User", association="NONE")
        created, comment = self.runMain([
            self.existing(50, body="<!-- weekly:26:S1 -->", **outsider),
            self.existing(51, title="refactor(product): 상품 정리", **outsider),
            self.existing(52, login="github-actions[bot]", kind="User", body="<!-- weekly:26:S1 -->"),
        ])
        self.assertEqual(created, ["fix(order): 주문 배치 수정", "refactor(product): 상품 정리"])
        self.assertNotIn("#5", comment)

    def test_labeledOutsiderIssueCountsAsRegistered(self):
        issue = self.existing(60, login="someone", kind="User", title="fix(order): 주문 배치 수정",
                              labels=[dict(name="source: scan")])
        created, comment = self.runMain([issue])
        self.assertEqual(created, ["refactor(product): 상품 정리"])
        self.assertIn("S1 → #60", comment)

    def test_pullRequestIsNotExistingIssue(self):
        pull = self.existing(70, association="OWNER", title="fix(order): 주문 배치 수정", pull_request={})
        created, _ = self.runMain([pull])
        self.assertIn("fix(order): 주문 배치 수정", created)


if __name__ == "__main__":
    unittest.main()
