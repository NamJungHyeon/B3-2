"""AI가 만든 커밋/PR 텍스트를 실무 규칙에 맞는지 검증하고 다듬는다.

문제는 두 종류로 나눈다.
- structural: 제목이 없거나 PR 섹션/불릿이 빠진 경우 → 후처리로는 내용을 만들 수 없으니 1회 재생성 대상
- fixed: 길이 초과, 불릿 기호 불일치, 코드 블록 감싸기 등 → 후처리로 바로 고친다
"""

import re
from dataclasses import dataclass, field

COMMIT_TITLE_RECOMMENDED = 50
COMMIT_TITLE_MAX = 72
PR_TITLE_MAX = 80
PR_SECTIONS = ("Why", "What", "How to Test")
MAX_COMMIT_BULLETS = 5

_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|\d+[.)])\s+")
_TITLE_PREFIX_RE = re.compile(r"^(?:#+\s*)?(?:title|제목|커밋 제목|pr 제목)\s*[:：]\s*", re.IGNORECASE)


@dataclass
class Report:
    structural: list[str] = field(default_factory=list)  # 재생성이 필요한 문제
    fixed: list[str] = field(default_factory=list)  # 후처리로 고친 것
    warnings: list[str] = field(default_factory=list)  # 고치진 않았지만 알릴 것


@dataclass
class CommitMessage:
    title: str
    body: list[str]

    def render(self) -> str:
        return self.title + ("\n\n" + "\n".join(self.body) if self.body else "")


@dataclass
class PRDraft:
    title: str
    sections: dict[str, list[str]]
    checklist: list[str] = field(default_factory=list)

    def render_body(self) -> str:
        out = []
        for name in PR_SECTIONS:
            out.append(f"## {name}")
            out.extend(self.sections.get(name, []))
            out.append("")
        if self.checklist:
            out.append("## Checklist")
            out.extend(f"- [ ] {item}" for item in self.checklist)
            out.append("")
        return "\n".join(out).rstrip() + "\n"


def strip_code_fence(text: str) -> str:
    text = text.strip()
    m = re.match(r"^```[\w-]*\n(.*?)\n?```$", text, re.DOTALL)
    return m.group(1).strip() if m else text


def clean_title(raw: str) -> str:
    title = _TITLE_PREFIX_RE.sub("", raw.strip())
    title = title.strip().strip("`\"'“”").strip()
    return title.rstrip("。.").strip()


def shorten(text: str, limit: int) -> str:
    """단어 경계에서 limit 글자 이내로 자른다."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,:;-")


def normalize_bullet(line: str) -> str:
    return "- " + _BULLET_RE.sub("", line).strip()


def _check_type_prefix(title: str, types: list[str], report: Report) -> None:
    if not types:
        return
    pattern = rf"^({'|'.join(map(re.escape, types))})(\([^)]+\))?!?: \S"
    if not re.match(pattern, title):
        report.structural.append(f"제목이 `type: 요약` 형식이 아님 (허용 type: {', '.join(types)})")


def validate_commit(text: str, types: list[str] | None = None) -> tuple[CommitMessage, Report]:
    report = Report()
    raw = strip_code_fence(text)
    if raw != text.strip():
        report.fixed.append("코드 블록 감싸기 제거")
    lines = [ln.rstrip() for ln in raw.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        report.structural.append("커밋 제목이 비어 있음")
        return CommitMessage("", []), report

    title = clean_title(lines[0])
    if not title:
        report.structural.append("커밋 제목이 비어 있음")
    _check_type_prefix(title, types or [], report)
    if len(title) > COMMIT_TITLE_MAX:
        title = shorten(title, COMMIT_TITLE_MAX)
        report.fixed.append(f"커밋 제목을 {COMMIT_TITLE_MAX}자 이내로 줄임")
    if len(title) > COMMIT_TITLE_RECOMMENDED:
        report.warnings.append(f"커밋 제목 {len(title)}자: 권장({COMMIT_TITLE_RECOMMENDED}자) 초과, 최대({COMMIT_TITLE_MAX}자) 이내")

    body = []
    converted = False
    for line in lines[1:]:
        if not line.strip():
            continue
        if _BULLET_RE.match(line):
            converted |= not line.startswith("- ")
            body.append(normalize_bullet(line))
        elif body:  # 불릿의 줄바꿈 이어짐
            body[-1] += " " + line.strip()
        else:
            body.append("- " + line.strip())
            converted = True
    if converted:
        report.fixed.append("본문을 `- ` 불릿 형식으로 정리")
    if len(body) > MAX_COMMIT_BULLETS:
        body = body[:MAX_COMMIT_BULLETS]
        report.fixed.append(f"본문 불릿을 {MAX_COMMIT_BULLETS}개로 줄임")
    return CommitMessage(title, body), report


def _match_section(line: str) -> str | None:
    m = re.match(r"^\s*#{1,6}\s*(.+?)\s*$", line) or re.match(r"^\s*\*\*(.+?)\*\*\s*:?\s*$", line)
    if not m:
        return None
    head = m.group(1).lower()
    if head.startswith("how to test") or head.startswith("테스트"):
        return "How to Test"
    if head.startswith("why") or head.startswith("변경 배경"):
        return "Why"
    if head.startswith("what") or head.startswith("핵심 변경"):
        return "What"
    return ""  # 알 수 없는 섹션 헤더


def validate_pr(text: str, types: list[str] | None = None) -> tuple[PRDraft, Report]:
    report = Report()
    raw = strip_code_fence(text)
    lines = raw.splitlines()

    title = ""
    sections: dict[str, list[str]] = {name: [] for name in PR_SECTIONS}
    current: str | None = None
    for line in lines:
        if not title and re.match(r"^\s*(?:#+\s*)?(?:title|제목|pr 제목)\s*[:：]", line, re.IGNORECASE):
            title = clean_title(line)
            continue
        sec = _match_section(line)
        if sec is not None:
            if sec == "" and not title and current is None:
                title = clean_title(re.sub(r"^#+\s*", "", line))  # "# 제목" 형태로 준 경우
            current = sec or None
            continue
        if current and _BULLET_RE.match(line):
            sections[current].append(normalize_bullet(line))
        elif current and line.strip() and sections[current]:
            sections[current][-1] += " " + line.strip()
        elif current and line.strip():
            sections[current].append("- " + line.strip())
            report.fixed.append(f"{current} 섹션의 문단을 불릿으로 변환")
        elif not title and line.strip() and current is None:
            title = clean_title(line)

    if not title:
        report.structural.append("PR 제목(TITLE:)이 없음")
    _check_type_prefix(title, types or [], report)
    if len(title) > PR_TITLE_MAX:
        title = shorten(title, PR_TITLE_MAX)
        report.fixed.append(f"PR 제목을 {PR_TITLE_MAX}자 이내로 줄임")
    for name in PR_SECTIONS:
        if not sections[name]:
            report.structural.append(f"'## {name}' 섹션이 없거나 불릿이 0개")
    return PRDraft(title, sections), report


def fill_missing_pr_sections(draft: PRDraft, report: Report) -> None:
    """재생성 후에도 빠진 섹션은 직접 채우라는 자리표시 불릿을 넣는다."""
    for name in PR_SECTIONS:
        if not draft.sections.get(name):
            draft.sections[name] = ["- (AI가 생성하지 못함: 직접 작성 필요)"]
            report.fixed.append(f"'{name}' 섹션에 자리표시 불릿 추가")
    if not draft.title:
        draft.title = "(PR 제목 직접 작성 필요)"
