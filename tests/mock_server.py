"""테스트용 가짜 Messages API 서버. 실제 API Key 없이 전체 흐름을 검증한다."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def text_response(text: str, stop_reason: str = "end_turn") -> tuple[int, dict]:
    return 200, {
        "id": "msg_mock",
        "type": "message",
        "role": "assistant",
        "model": "mock-model",
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 1200, "output_tokens": 150},
    }


def error_response(status: int, err_type: str, message: str) -> tuple[int, dict]:
    return status, {"type": "error", "error": {"type": err_type, "message": message}}


class MockAPI:
    """responses 큐에서 하나씩 꺼내 응답하고, 받은 요청을 requests에 기록한다."""

    def __init__(self, responses: list[tuple[int, dict]]):
        self.responses = list(responses)
        self.requests: list[dict] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("content-length", 0))
                api.requests.append({
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": json.loads(self.rfile.read(length)),
                })
                status, payload = api.responses.pop(0) if api.responses else text_response("(empty)")
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
