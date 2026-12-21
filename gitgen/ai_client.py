"""Anthropic Messages API를 REST(HTTP POST)로 직접 호출한다.

외부 패키지 없이 표준 라이브러리 urllib만 사용한다.
요청 구성 → 전송 → 응답 파싱 → 예외 변환 흐름이 이 파일 하나에 모두 보인다.

  POST {base_url}/v1/messages (Anthropic 직접 연결 또는 Codyssey Anthropic 호환)
  headers: x-api-key, anthropic-version, content-type
  body:    model, max_tokens, system, messages, (temperature), (output_config.effort)
"""

import json
import os
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
API_KEY_ENV = "AI_API_KEY"
FALLBACK_KEY_ENV = "ANTHROPIC_API_KEY"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_MAX_TOKENS = 8192
DEFAULT_TIMEOUT = 120
CODYSSEY_KEY_ENV = "CODYSSEY_API_KEY"


@dataclass(frozen=True)
class APIProvider:
    key_env: str
    base_url_env: str
    base_url: str
    default_model: str
    direct_anthropic: bool = False


ANTHROPIC = APIProvider(API_KEY_ENV, "AI_API_BASE_URL", DEFAULT_BASE_URL, DEFAULT_MODEL, True)
CODYSSEY = APIProvider(CODYSSEY_KEY_ENV, "CODYSSEY_API_BASE_URL", "https://copa.codyssey.kr", "claude-sonnet-4")
PROVIDERS = {"anthropic": ANTHROPIC, "codyssey": CODYSSEY}

# temperature 등 샘플링 파라미터를 받지 않는 최신 모델 (보내면 400). 접두어로 비교한다.
NO_SAMPLING_PREFIXES = ("claude-opus-5", "claude-opus-4-7", "claude-opus-4-8", "claude-sonnet-5", "claude-fable")
# output_config.effort 를 지원하는 모델
EFFORT_PREFIXES = ("claude-opus-5", "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8",
                   "claude-sonnet-5", "claude-sonnet-4-6", "claude-fable")
# 안전 분류기가 요청을 거절(refusal)하면 서버가 다른 모델로 자동 재시도하도록 하는 옵션을 붙일 모델
FALLBACK_PREFIXES = ("claude-opus-5", "claude-sonnet-5-5", "claude-fable")
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(Exception):
    """사용자에게 보여줄 원인 메시지를 담은 API 오류."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


@dataclass
class AIResponse:
    text: str
    model: str
    stop_reason: str
    input_tokens: int
    output_tokens: int


def select_provider(name: str | None = None) -> APIProvider:
    if name:
        return PROVIDERS[name]
    return CODYSSEY if os.environ.get(CODYSSEY_KEY_ENV, "").strip() else ANTHROPIC


def get_api_key(provider: APIProvider = ANTHROPIC) -> str:
    key = os.environ.get(provider.key_env, "").strip()
    if not key and provider.direct_anthropic:
        key = os.environ.get(FALLBACK_KEY_ENV, "").strip()
    if not key:
        raise AIError(
            f"{provider.key_env} 환경변수가 설정되지 않았습니다.",
            hint=f'export {provider.key_env}="YOUR_KEY"',
        )
    if provider.direct_anthropic and key.startswith("sk-cody-"):
        raise AIError("코디세이 키는 Anthropic 서버에 보내지 않습니다.",
                      hint=f"코디세이 키는 {CODYSSEY_KEY_ENV}에 설정하세요.")
    return key


def supports_temperature(model: str) -> bool:
    return not model.startswith(NO_SAMPLING_PREFIXES)


def supports_effort(model: str) -> bool:
    return model.startswith(EFFORT_PREFIXES)


class AIClient:
    def __init__(self, api_key: str, *, provider: APIProvider = ANTHROPIC, model: str | None = None,
                 max_tokens: int = DEFAULT_MAX_TOKENS, temperature: float | None = None,
                 effort: str | None = None, timeout: int = DEFAULT_TIMEOUT):
        self.api_key = api_key
        self.provider = provider
        self.model = model or provider.default_model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.effort = effort
        self.timeout = timeout
        self.base_url = (os.environ.get(provider.base_url_env) or provider.base_url).rstrip("/")
        self.call_count = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def build_request(self, system: str, user: str) -> tuple[dict, dict]:
        body: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.provider.direct_anthropic and self.effort:
            body["output_config"] = {"effort": self.effort}
        headers = {
            "content-type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
        }
        if self.provider.direct_anthropic and self.model.startswith(FALLBACK_PREFIXES):
            body["fallbacks"] = "default"
            headers["anthropic-beta"] = FALLBACK_BETA
        return body, headers

    def generate(self, system: str, user: str) -> AIResponse:
        body, headers = self.build_request(system, user)
        req = urllib.request.Request(
            f"{self.base_url}/v1/messages",
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        self.call_count += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise _http_error(exc, self.provider, self.api_key) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise AIError(f"API 응답 시간 초과({self.timeout}초).", hint="--timeout 값을 늘리거나 잠시 후 다시 시도") from exc
        except urllib.error.URLError as exc:
            raise AIError(
                f"네트워크 오류로 API에 연결하지 못했습니다: {exc.reason}",
                hint=f"인터넷 연결, 프록시, {self.provider.base_url_env} 설정 확인",
            ) from exc
        except json.JSONDecodeError as exc:
            raise AIError("API 응답을 JSON으로 해석하지 못했습니다.") from exc
        return self._parse(payload)

    def _parse(self, payload: dict) -> AIResponse:
        usage = payload.get("usage", {})
        self.usage["input_tokens"] += usage.get("input_tokens", 0)
        self.usage["output_tokens"] += usage.get("output_tokens", 0)
        stop = payload.get("stop_reason", "")
        if stop == "refusal":
            details = payload.get("stop_details") or {}
            raise AIError(f"모델이 요청을 거절했습니다 (category: {details.get('category')}).",
                          hint="diff에 민감한 내용이 있다면 --safe-mode 사용")
        # 최신 모델은 thinking 블록이 함께 오므로 type == "text" 블록만 모은다.
        text = "".join(b.get("text", "") for b in payload.get("content", []) if b.get("type") == "text").strip()
        if stop == "max_tokens":
            raise AIError(f"응답이 max_tokens({self.max_tokens}) 한도에서 잘렸습니다.",
                          hint="--max-tokens 값을 늘려서 다시 실행")
        if not text:
            raise AIError("API 응답에 텍스트가 없습니다.")
        return AIResponse(text, payload.get("model", self.model), stop,
                          usage.get("input_tokens", 0), usage.get("output_tokens", 0))


def _http_error(exc: urllib.error.HTTPError, provider: APIProvider, api_key: str) -> AIError:
    try:
        detail = json.loads(exc.read().decode("utf-8")).get("error", {})
        api_type, api_msg = detail.get("type", ""), detail.get("message", "")
    except Exception:  # 응답 본문이 JSON이 아닐 수 있다
        api_type, api_msg = "", ""
    cause = f"{api_type}: {api_msg}".strip(": ") or str(exc.reason)
    if api_key:
        cause = cause.replace(api_key, "[MASKED:api_key]")
    status = exc.code
    if status == 401:
        hint = (f'export {provider.key_env}="YOUR_KEY"' if provider.direct_anthropic else
                f"코디세이 콘솔에서 발급한 활성 Anthropic 호환 키를 {provider.key_env}에 설정하세요.")
        return AIError(f"인증 실패(401) - API Key가 올바르지 않습니다. ({cause})", hint=hint)
    if status == 403:
        return AIError(f"권한 없음(403) - 이 키로 해당 모델/기능을 쓸 수 없습니다. ({cause})")
    if status == 404:
        return AIError(f"찾을 수 없음(404) - 모델 이름을 확인하세요. ({cause})", hint=f"--model {provider.default_model}")
    if status == 429:
        retry = exc.headers.get("retry-after") if exc.headers else None
        wait = f" {retry}초 후" if retry else " 잠시 후"
        return AIError(f"요청 한도 초과(429) -{wait} 다시 시도하세요. ({cause})")
    if status == 400:
        hint = None
        if "temperature" in api_msg:
            haiku = "claude-haiku-4-5" if provider.direct_anthropic else "claude-haiku-4"
            hint = f"이 모델은 temperature를 지원하지 않습니다. --model {haiku} 로 바꾸거나 --temperature를 빼세요"
        return AIError(f"잘못된 요청(400) - {cause}", hint=hint)
    if status == 529 or status >= 500:
        return AIError(f"API 서버 오류({status}) - 서버 과부하/장애입니다. 잠시 후 다시 시도하세요. ({cause})")
    return AIError(f"API 호출 실패({status}) - {cause}")
