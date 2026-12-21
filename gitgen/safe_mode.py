"""diff를 AI API로 보내기 전에 민감정보를 가리고 전송량을 제한한다.

--safe-mode ON 일 때 적용하는 정책
  (A) 마스킹: API Key/토큰/비밀번호/이메일/전화번호/주민번호 등 정규식 패턴을 [MASKED:종류]로 치환
  (B) 전송 제한: 최대 N개 파일, 최대 M줄(diff 기준)만 전송. 초과분은 파일명만 알린다.
  (C) 제외: .env, *.pem, *.key 같은 민감 파일은 diff 내용을 아예 보내지 않는다.

--safe-mode OFF 일 때는 diff를 그대로 보내되, 민감 패턴이 발견되면 경고만 한다.
"""

import fnmatch
import re
from dataclasses import dataclass, field

DEFAULT_MAX_FILES = 10
DEFAULT_MAX_LINES = 200

# safe-mode와 무관하게 적용하는 비용 보호 상한 (문자 수)
HARD_LIMIT_CHARS = 60_000

# (이름, 정규식) — 이름은 [MASKED:이름] 으로 표시된다. 위에서부터 순서대로 적용한다.
DEFAULT_PATTERNS: list[tuple[str, str]] = [
    ("private_key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ("codyssey_key", r"\bsk-cody-[A-Za-z0-9_-]+"),
    ("anthropic_key", r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    ("openai_key", r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    ("aws_access_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("github_token", r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ("slack_token", r"\bxox[abprs]-[A-Za-z0-9\-]{10,}\b"),
    ("google_api_key", r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    ("jwt", r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
    # key = "value" 형태: 키 이름은 남기고 값만 가린다 (그룹 1 = 접두부)
    (
        "secret_assignment",
        r"""(?i)((?:api[_-]?key|secret|token|passw(?:or)?d|pwd|access[_-]?key)[A-Za-z0-9_]*["']?\s*[:=]\s*["']?)(?!\[MASKED)[^\s"',;]{6,}""",
    ),
    ("email", r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ("kr_rrn", r"\b\d{6}-[1-4]\d{6}\b"),
    ("phone", r"\b01[016789]-?\d{3,4}-?\d{4}\b"),
]

DEFAULT_EXCLUDE_GLOBS = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx",
    "id_rsa*", "id_ed25519*", "*credentials*", "*secret*",
]


@dataclass
class SafePolicy:
    enabled: bool = False
    max_files: int = DEFAULT_MAX_FILES
    max_lines: int = DEFAULT_MAX_LINES
    patterns: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_PATTERNS))
    exclude_globs: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_GLOBS))


@dataclass
class SafeResult:
    diff: str
    masked: dict[str, int] = field(default_factory=dict)
    excluded_files: list[str] = field(default_factory=list)
    omitted_files: list[str] = field(default_factory=list)  # 파일 수 제한으로 빠진 파일
    truncated_files: list[str] = field(default_factory=list)  # 줄 수 제한으로 잘린 파일
    original_lines: int = 0
    sent_lines: int = 0

    @property
    def masked_total(self) -> int:
        return sum(self.masked.values())


def split_by_file(diff: str) -> list[tuple[str, str]]:
    """diff 텍스트를 `diff --git` 헤더 기준으로 (경로, 블록) 목록으로 나눈다."""
    blocks: list[tuple[str, str]] = []
    current: list[str] = []
    path = ""
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current:
                blocks.append((path, "".join(current)))
            current = [line]
            path = line.rstrip("\n").split(" b/", 1)[-1]
        else:
            current.append(line)
    if current:
        blocks.append((path, "".join(current)))
    return blocks


def _is_excluded(path: str, globs: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, g) or fnmatch.fnmatch(path, g) for g in globs)


def mask_text(text: str, patterns: list[tuple[str, str]]) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for name, regex in patterns:
        compiled = re.compile(regex)
        keep_prefix = compiled.groups >= 1

        def repl(m: re.Match, name=name, keep_prefix=keep_prefix) -> str:
            prefix = m.group(1) if keep_prefix and m.group(1) else ""
            return f"{prefix}[MASKED:{name}]"

        text, n = compiled.subn(repl, text)
        if n:
            counts[name] = counts.get(name, 0) + n
    return text, counts


def detect(text: str, patterns: list[tuple[str, str]]) -> dict[str, int]:
    """마스킹은 하지 않고 민감 패턴이 몇 건인지 센다 (safe-mode OFF 경고용)."""
    return mask_text(text, patterns)[1]


def apply(diff: str, policy: SafePolicy) -> SafeResult:
    result = SafeResult(diff=diff, original_lines=len(diff.splitlines()))
    if not policy.enabled:
        result.sent_lines = result.original_lines
        return result

    kept: list[str] = []
    budget = policy.max_lines
    file_count = 0
    for path, block in split_by_file(diff):
        if _is_excluded(path, policy.exclude_globs):
            result.excluded_files.append(path)
            continue
        if file_count >= policy.max_files or budget <= 0:
            result.omitted_files.append(path)
            continue
        file_count += 1

        block, counts = mask_text(block, policy.patterns)
        for k, v in counts.items():
            result.masked[k] = result.masked.get(k, 0) + v

        lines = block.splitlines(keepends=True)
        if len(lines) > budget:
            lines = lines[:budget] + [f"... ({len(block.splitlines()) - budget}줄 생략: safe-mode 줄 수 제한)\n"]
            result.truncated_files.append(path)
            budget = 0
        else:
            budget -= len(lines)
        kept.append("".join(lines))

    result.diff = "".join(kept)
    result.sent_lines = len(result.diff.splitlines())
    return result


def hard_limit(diff: str) -> tuple[str, bool]:
    """safe-mode 여부와 관계없이 지나치게 큰 diff를 잘라 비용 폭증을 막는다."""
    if len(diff) <= HARD_LIMIT_CHARS:
        return diff, False
    return diff[:HARD_LIMIT_CHARS] + "\n... (diff가 너무 커서 이후 내용 생략)\n", True
