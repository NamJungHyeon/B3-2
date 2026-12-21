"""main.py 를 실제 프로세스로 실행해 수집 → API 호출 → 검증 → 출력 흐름 전체를 확인한다."""

import json
import os
import socket
import unittest

from tests.helpers import git, make_repo, run_cli, write
from tests.mock_server import MockAPI, error_response, text_response

COMMIT_TEXT = "feat: 인사 문구 변경\n\n- app.py의 hello() 반환값을 'hello'로 변경\n- 새 설정 파일 config.py 추가"
PR_TEXT = """TITLE: feat: 인사 기능 개선

## Why
- 인사 문구를 통일할 필요가 있었습니다.

## What
- app.py hello() 반환값 변경

## How to Test
- python -c "import app; print(app.hello())"
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class E2ETest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        write(self.repo, "app.py", "def hello():\n    return 'hello'\n")
        write(self.repo, "config.py", "TIMEOUT = 3\n")

    def env(self, url: str) -> dict:
        return {"AI_API_KEY": "test-key", "AI_API_BASE_URL": url}

    def test_commit_flow(self):
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", env=self.env(api.url))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[INFO] Git status 수집 완료: 2개 파일 변경 감지", r.stdout)
        self.assertIn("--- Commit Message ---", r.stdout)
        self.assertIn("feat: 인사 문구 변경", r.stdout)
        self.assertIn("AI API 호출 횟수: 1회", r.stdout)
        req = api.requests[0]
        self.assertEqual(req["path"], "/v1/messages")
        headers = {k.lower(): v for k, v in req["headers"].items()}
        self.assertEqual(headers["x-api-key"], "test-key")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertEqual(req["body"]["model"], "claude-opus-5-5")
        self.assertEqual(req["body"]["output_config"], {"effort": "low"})
        self.assertNotIn("temperature", req["body"])
        self.assertIn("config.py", req["body"]["messages"][0]["content"])

    def test_cli_params_are_sent(self):
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", "--model", "claude-haiku-4-5", "--temperature", "0.2",
                        "--max-tokens", "500", env=self.env(api.url))
        self.assertEqual(r.returncode, 0, r.stderr)
        body = api.requests[0]["body"]
        self.assertEqual((body["model"], body["temperature"], body["max_tokens"]), ("claude-haiku-4-5", 0.2, 500))
        self.assertNotIn("output_config", body)

    def test_temperature_ignored_for_unsupported_model(self):
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", "--temperature", "0.9", env=self.env(api.url))
        self.assertIn("temperature를 지원하지 않아", r.stdout)
        self.assertNotIn("temperature", api.requests[0]["body"])

    def test_pr_flow_and_output_file(self):
        git(self.repo, "checkout", "-q", "-b", "feature/hello")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "wip")
        out = os.path.join(self.repo, "pr.md")
        with MockAPI([text_response(PR_TEXT)]) as api:
            r = run_cli(self.repo, "pr", "-o", out, env=self.env(api.url))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[INFO] 현재 브랜치: feature/hello", r.stdout)
        for head in ("--- PR Title ---", "--- PR Body ---", "## Why", "## What", "## How to Test"):
            self.assertIn(head, r.stdout)
        with open(out, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("feat: 인사 기능 개선"))

    def test_pr_regenerates_once_when_sections_missing(self):
        bad = "TITLE: x\n\n## What\n- 변경"
        with MockAPI([text_response(bad), text_response(PR_TEXT)]) as api:
            r = run_cli(self.repo, "pr", env=self.env(api.url))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1회 재생성", r.stdout)
        self.assertIn("AI API 호출 횟수: 2회", r.stdout)
        self.assertIn("형식 규칙을 어겼다", api.requests[1]["body"]["messages"][0]["content"])

    def test_no_changes(self):
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "all")
        r = run_cli(self.repo, "commit")  # API Key 없이도 먼저 종료되어야 한다
        self.assertEqual(r.returncode, 0)
        self.assertIn("변경 사항이 없습니다", r.stdout)

    def test_missing_api_key(self):
        r = run_cli(self.repo, "commit")
        self.assertEqual(r.returncode, 1)
        self.assertIn("[ERROR] AI_API_KEY 환경변수가 설정되지 않았습니다.", r.stderr)
        self.assertIn('export AI_API_KEY="YOUR_KEY"', r.stderr)

    def test_auth_failure(self):
        with MockAPI([error_response(401, "authentication_error", "invalid x-api-key")]) as api:
            r = run_cli(self.repo, "commit", env=self.env(api.url))
        self.assertEqual(r.returncode, 1)
        self.assertIn("인증 실패(401)", r.stderr)
        self.assertIn("invalid x-api-key", r.stderr)

    def test_rate_limit_and_server_error(self):
        for status, expect in ((429, "요청 한도 초과(429)"), (529, "API 서버 오류(529)")):
            with MockAPI([error_response(status, "x_error", "busy")]) as api:
                r = run_cli(self.repo, "commit", env=self.env(api.url))
            self.assertIn(expect, r.stderr)

    def test_network_error(self):
        r = run_cli(self.repo, "commit", env=self.env(f"http://127.0.0.1:{free_port()}"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("네트워크 오류", r.stderr)

    def test_safe_mode_masks_before_sending(self):
        secret = "sk-ant-api03-" + "z" * 30
        write(self.repo, "settings.py", f'API_KEY = "{secret}"\nOWNER = "me@example.com"\n')
        write(self.repo, ".env", f"KEY={secret}\n")
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", "--safe-mode", env=self.env(api.url))
        sent = json.dumps(api.requests[0]["body"], ensure_ascii=False)
        self.assertNotIn(secret, sent)
        self.assertNotIn("me@example.com", sent)
        self.assertIn("[SAFE] 민감 파일 제외: .env", r.stdout)

    def test_safe_mode_off_warns(self):
        write(self.repo, "settings.py", 'API_KEY = "sk-ant-api03-' + "z" * 30 + '"\n')
        r = run_cli(self.repo, "commit", "--dry-run")
        self.assertIn("--safe-mode 사용을 권장", r.stdout)

    def test_convention_file_applied(self):
        write(self.repo, ".ai-gitgen.json", json.dumps({"name": "team", "commit": {"types": ["feat", "fix"]}}))
        with MockAPI([text_response("인사 문구 변경"), text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", env=self.env(api.url))
        self.assertIn("컨벤션 적용: team", r.stdout)
        self.assertIn("type은 다음 중 하나: feat, fix", api.requests[0]["body"]["system"])
        self.assertEqual(len(api.requests), 2)  # prefix 위반으로 1회 재생성

    def test_codyssey_commit_uses_anthropic_compatible_request(self):
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", "--effort", "high", env={
                "CODYSSEY_API_KEY": "mock-codyssey-key", "CODYSSEY_API_BASE_URL": api.url,
                "AI_API_KEY": "mock-direct-key", "AI_API_BASE_URL": "http://127.0.0.1:1",
            })
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--- Commit Message ---", r.stdout)
        req = api.requests[0]
        self.assertEqual(req["path"], "/v1/messages")
        headers = {k.lower(): v for k, v in req["headers"].items()}
        self.assertEqual(headers["x-api-key"], "mock-codyssey-key")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("authorization", headers)
        self.assertNotIn("anthropic-beta", headers)
        self.assertEqual(set(req["body"]), {"model", "system", "max_tokens", "messages"})
        self.assertEqual(req["body"]["model"], "claude-sonnet-4")
        self.assertEqual(req["body"]["max_tokens"], 8192)

    def test_codyssey_pr_parameters_and_key_masking(self):
        dummy_key = "sk-cody-live-test-only-not-a-real-key"
        write(self.repo, "note.txt", "Example value: " + dummy_key + "\n")
        with MockAPI([text_response(PR_TEXT)]) as api:
            r = run_cli(self.repo, "pr", "--provider", "codyssey", "--safe-mode", "--model", "claude-haiku-4",
                        "--temperature", "0.2", "--max-tokens", "512", env={
                            "CODYSSEY_API_KEY": "mock-codyssey-key", "CODYSSEY_API_BASE_URL": api.url})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--- PR Body ---", r.stdout)
        body = api.requests[0]["body"]
        self.assertEqual((body["model"], body["temperature"], body["max_tokens"]), ("claude-haiku-4", 0.2, 512))
        self.assertNotIn(dummy_key, body["messages"][0]["content"])
        self.assertIn("[MASKED:codyssey_key]", body["messages"][0]["content"])

    def test_codyssey_requires_its_own_key(self):
        r = run_cli(self.repo, "commit", "--provider", "codyssey", env={"AI_API_KEY": "mock-direct-key"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("CODYSSEY_API_KEY 환경변수가 설정되지 않았습니다", r.stderr)

    def test_codyssey_key_in_direct_variable_is_rejected(self):
        with MockAPI([text_response(COMMIT_TEXT)]) as api:
            r = run_cli(self.repo, "commit", env={"AI_API_KEY": "sk-cody-live-fake", "AI_API_BASE_URL": api.url})
        self.assertEqual(r.returncode, 1)
        self.assertIn("CODYSSEY_API_KEY", r.stderr)
        self.assertEqual(api.requests, [])

    def test_codyssey_auth_error_hints_without_echoing_key(self):
        dummy_key = "mock-codyssey-key"
        with MockAPI([error_response(401, "authentication_error", f"invalid key: {dummy_key}")]) as api:
            r = run_cli(self.repo, "commit", env={"CODYSSEY_API_KEY": dummy_key, "CODYSSEY_API_BASE_URL": api.url})
        self.assertEqual(r.returncode, 1)
        self.assertIn("인증 실패(401)", r.stderr)
        self.assertIn("CODYSSEY_API_KEY", r.stderr)
        self.assertNotIn(dummy_key, r.stderr)

    def test_not_repo_root(self):
        os.makedirs(os.path.join(self.repo, "sub"))
        r = run_cli(os.path.join(self.repo, "sub"), "commit")
        self.assertIn("프로젝트 루트 디렉터리에서 실행하세요", r.stderr)


if __name__ == "__main__":
    unittest.main()
