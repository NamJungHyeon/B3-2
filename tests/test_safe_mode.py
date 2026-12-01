import unittest

from gitgen import safe_mode

FAKE_ANTHROPIC = "sk-ant-api03-" + "x" * 30
FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"


def file_block(path: str, lines: int, extra: str = "") -> str:
    body = "".join(f"+line {i}\n" for i in range(lines))
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1 @@\n{extra}{body}"


class MaskTest(unittest.TestCase):
    def test_masks_keys_email_phone(self):
        text = (f'API_KEY = "{FAKE_ANTHROPIC}"\naws={FAKE_AWS}\n'
                "contact: dev@example.com 010-1234-5678\n")
        masked, counts = safe_mode.mask_text(text, safe_mode.DEFAULT_PATTERNS)
        self.assertNotIn(FAKE_ANTHROPIC, masked)
        self.assertNotIn(FAKE_AWS, masked)
        self.assertNotIn("dev@example.com", masked)
        self.assertNotIn("010-1234-5678", masked)
        self.assertIn("[MASKED:", masked)
        self.assertIn("email", counts)

    def test_secret_assignment_keeps_key_name(self):
        masked, _ = safe_mode.mask_text("password=hunter2hunter2\n", safe_mode.DEFAULT_PATTERNS)
        self.assertEqual(masked, "password=[MASKED:secret_assignment]\n")


    def test_key_in_assignment_is_masked_once(self):
        masked, counts = safe_mode.mask_text(f'API_KEY = "{FAKE_ANTHROPIC}"', safe_mode.DEFAULT_PATTERNS)
        self.assertEqual(masked, 'API_KEY = "[MASKED:anthropic_key]"')
        self.assertEqual(counts, {"anthropic_key": 1})


class PolicyTest(unittest.TestCase):
    def test_off_sends_everything(self):
        diff = file_block("a.py", 5, f"+k={FAKE_AWS}\n")
        result = safe_mode.apply(diff, safe_mode.SafePolicy(enabled=False))
        self.assertEqual(result.diff, diff)

    def test_excludes_sensitive_files(self):
        diff = file_block(".env", 2) + file_block("app.py", 2)
        result = safe_mode.apply(diff, safe_mode.SafePolicy(enabled=True))
        self.assertEqual(result.excluded_files, [".env"])
        self.assertNotIn(".env b/.env", result.diff)

    def test_file_and_line_limits(self):
        diff = "".join(file_block(f"f{i}.py", 50) for i in range(5))
        result = safe_mode.apply(diff, safe_mode.SafePolicy(enabled=True, max_files=3, max_lines=80))
        self.assertLessEqual(result.sent_lines, 81)  # 80줄 + 생략 안내 1줄
        self.assertEqual(result.omitted_files, ["f2.py", "f3.py", "f4.py"])
        self.assertEqual(result.truncated_files, ["f1.py"])

    def test_extra_pattern(self):
        policy = safe_mode.SafePolicy(enabled=True)
        policy.patterns.append(("internal_url", r"https?://[\w.-]+\.internal\S*"))
        result = safe_mode.apply(file_block("a.py", 1, "+url=http://db.corp.internal/x\n"), policy)
        self.assertEqual(result.masked.get("internal_url"), 1)


if __name__ == "__main__":
    unittest.main()
