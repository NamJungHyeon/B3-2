import unittest

from gitgen import validator


class CommitValidationTest(unittest.TestCase):
    def test_parses_title_and_bullets(self):
        msg, report = validator.validate_commit("feat: 로그인 추가\n\n- auth.py에 로그인 구현\n* 세션 저장")
        self.assertEqual(msg.title, "feat: 로그인 추가")
        self.assertEqual(msg.body, ["- auth.py에 로그인 구현", "- 세션 저장"])
        self.assertFalse(report.structural)

    def test_strips_code_fence_and_title_prefix(self):
        msg, report = validator.validate_commit("```\n제목: fix: 버그 수정.\n\n- a\n```")
        self.assertEqual(msg.title, "fix: 버그 수정")
        self.assertIn("코드 블록 감싸기 제거", report.fixed)

    def test_long_title_is_shortened_to_72(self):
        title = "feat: " + " ".join(["word"] * 30)
        msg, report = validator.validate_commit(title)
        self.assertLessEqual(len(msg.title), validator.COMMIT_TITLE_MAX)
        self.assertTrue(any("72" in f for f in report.fixed))

    def test_title_over_50_warns(self):
        msg, report = validator.validate_commit("feat: " + "a" * 50)
        self.assertTrue(report.warnings)

    def test_convention_type_prefix_enforced(self):
        _, report = validator.validate_commit("로그인 추가", types=["feat", "fix"])
        self.assertTrue(report.structural)
        _, report = validator.validate_commit("feat(auth): 로그인 추가", types=["feat", "fix"])
        self.assertFalse(report.structural)


class PRValidationTest(unittest.TestCase):
    GOOD = """TITLE: feat: PR 생성기 추가

## Why
- 작성 시간이 오래 걸림

## What
- cli.py 추가
- validator.py 추가

## How to Test
- python main.py pr
"""

    def test_parses_sections(self):
        draft, report = validator.validate_pr(self.GOOD)
        self.assertEqual(draft.title, "feat: PR 생성기 추가")
        self.assertEqual(len(draft.sections["What"]), 2)
        self.assertFalse(report.structural)
        body = draft.render_body()
        for head in ("## Why", "## What", "## How to Test"):
            self.assertIn(head, body)

    def test_missing_section_is_structural(self):
        draft, report = validator.validate_pr("TITLE: x\n\n## Why\n- a\n\n## What\n- b\n")
        self.assertIn("'## How to Test' 섹션이 없거나 불릿이 0개", report.structural)
        validator.fill_missing_pr_sections(draft, report)
        self.assertTrue(draft.sections["How to Test"])

    def test_paragraph_becomes_bullet_and_title_truncated(self):
        text = "TITLE: " + "긴 제목 " * 30 + "\n## Why\n배경 문단\n## What\n- a\n## How to Test\n1. 실행"
        draft, report = validator.validate_pr(text)
        self.assertLessEqual(len(draft.title), validator.PR_TITLE_MAX)
        self.assertEqual(draft.sections["Why"], ["- 배경 문단"])
        self.assertEqual(draft.sections["How to Test"], ["- 실행"])


if __name__ == "__main__":
    unittest.main()
