"""팀 컨벤션 설정 파일(.ai-gitgen.json)을 읽는다.

설정 파일이 없으면 기본(범용) 규칙으로 동작한다. Python 3.10에서도 추가 패키지 없이
읽을 수 있도록 YAML/TOML 대신 JSON을 쓴다.
"""

import json
import os
from dataclasses import dataclass, field

CONFIG_FILENAME = ".ai-gitgen.json"


class ConventionError(Exception):
    pass


@dataclass
class Convention:
    name: str = "기본 규칙"
    language: str = "ko"
    commit_types: list[str] = field(default_factory=list)  # 비어 있으면 prefix 강제 안 함
    commit_use_scope: bool = False
    commit_title_style: str = ""
    commit_body_style: str = ""
    commit_examples: list[str] = field(default_factory=list)
    pr_title_style: str = ""
    pr_tone: str = ""
    pr_checklist: list[str] = field(default_factory=list)
    safe_mode: dict = field(default_factory=dict)
    source: str | None = None  # 읽어온 파일 경로 (기본 규칙이면 None)


def load(path: str | None, disabled: bool = False) -> Convention:
    if disabled:
        return Convention()
    if path is None:
        if not os.path.exists(CONFIG_FILENAME):
            return Convention()
        path = CONFIG_FILENAME
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError as exc:
        raise ConventionError(f"컨벤션 파일을 찾을 수 없습니다: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConventionError(f"컨벤션 파일 JSON 형식 오류 ({path}): {exc}") from exc

    commit = raw.get("commit", {})
    pr = raw.get("pr", {})
    return Convention(
        name=raw.get("name", path),
        language=raw.get("language", "ko"),
        commit_types=list(commit.get("types", [])),
        commit_use_scope=bool(commit.get("use_scope", False)),
        commit_title_style=commit.get("title_style", ""),
        commit_body_style=commit.get("body_style", ""),
        commit_examples=list(commit.get("examples", [])),
        pr_title_style=pr.get("title_style", ""),
        pr_tone=pr.get("tone", ""),
        pr_checklist=list(pr.get("checklist", [])),
        safe_mode=dict(raw.get("safe_mode", {})),
        source=path,
    )
