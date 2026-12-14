"""실제 이슈를 작성하지 않고 주간 등록의 요청 권한과 선택 범위를 확인한다."""
from pathlib import Path
import runpy
import unittest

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


if __name__ == "__main__":
    unittest.main()
