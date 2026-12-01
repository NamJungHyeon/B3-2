"""터미널 출력 도우미. 로그 접두사와 구획(구분선) 출력을 한곳에서 관리한다."""

import sys

LINE_WIDTH = 40


def info(message: str) -> None:
    print(f"[INFO] {message}")


def warn(message: str) -> None:
    print(f"[WARN] {message}")


def safe(message: str) -> None:
    print(f"[SAFE] {message}")


def done(message: str) -> None:
    print(f"[DONE] {message}")


def error(message: str, hint: str | None = None) -> None:
    print(f"[ERROR] {message}", file=sys.stderr)
    if hint:
        print(f"  예) {hint}", file=sys.stderr)


def section(title: str, content: str) -> None:
    """'--- 제목 ---' 헤더와 구분선으로 감싼 블록을 출력한다."""
    header = f"--- {title} ---"
    print()
    print(header)
    print(content.rstrip())
    print("-" * max(len(header), LINE_WIDTH))
