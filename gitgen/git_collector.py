"""git status / git diff 실행 결과를 수집한다.

변경 사항 수집은 과제 제약에 따라 `git status`, `git diff` 두 명령으로만 한다.
(`git rev-parse`는 실행 위치가 저장소 루트인지 검증하는 용도로만 쓴다.)
"""

import os
import subprocess
from dataclasses import dataclass, field

# 추적되지 않은(untracked) 파일이 이 크기를 넘으면 diff에 내용을 넣지 않는다.
MAX_UNTRACKED_BYTES = 100_000


class GitError(Exception):
    """git 명령 실패 또는 실행 위치 문제."""


@dataclass
class FileChange:
    status: str  # porcelain 상태 코드 (예: "M ", " M", "??", "A ")
    path: str


@dataclass
class GitChanges:
    branch: str
    files: list[FileChange]
    diff: str
    source: str  # diff를 어디서 얻었는지 (staged / working tree / branch)
    notes: list[str] = field(default_factory=list)

    @property
    def diff_line_count(self) -> int:
        return len(self.diff.splitlines())

    def is_empty(self) -> bool:
        return not self.files and not self.diff.strip()


def run_git(args: list[str], ok_codes: tuple[int, ...] = (0,)) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise GitError("git 명령을 찾을 수 없습니다. Git이 설치되어 있는지 확인하세요.") from exc
    if result.returncode not in ok_codes:
        raise GitError(f"git {' '.join(args)} 실패: {result.stderr.strip()}")
    return result.stdout


def ensure_repo_root() -> str:
    """현재 디렉터리가 Git 저장소의 루트인지 확인하고 루트 경로를 돌려준다."""
    try:
        top = run_git(["rev-parse", "--show-toplevel"]).strip()
    except GitError as exc:
        raise GitError("Git 저장소가 아닙니다. `git init`된 프로젝트 루트에서 실행하세요.") from exc
    if os.path.realpath(top) != os.path.realpath(os.getcwd()):
        raise GitError(f"프로젝트 루트 디렉터리에서 실행하세요. (루트: {top})")
    return top


def parse_status(porcelain: str) -> tuple[str, list[FileChange]]:
    """`git status --porcelain=v1 --branch` 출력을 (브랜치, 파일 목록)으로 나눈다."""
    branch = "(unknown)"
    files: list[FileChange] = []
    for line in porcelain.splitlines():
        if line.startswith("## "):
            head = line[3:]
            if head.startswith("No commits yet on "):
                branch = head.removeprefix("No commits yet on ")
            else:
                branch = head.split("...")[0].split(" ")[0]
            continue
        if len(line) < 4:
            continue
        status, path = line[:2], line[3:]
        if " -> " in path:  # rename: "old -> new"
            path = path.split(" -> ", 1)[1]
        files.append(FileChange(status=status, path=path.strip('"')))
    return branch, files


def _untracked_diff(paths: list[str]) -> str:
    """추적되지 않은 새 파일을 `git diff --no-index`로 diff 형태로 만든다."""
    chunks = []
    for path in paths:
        try:
            if os.path.getsize(path) > MAX_UNTRACKED_BYTES:
                chunks.append(f"diff --git a/{path} b/{path}\nnew file (내용 생략: 파일이 큼)\n")
                continue
        except OSError:
            continue
        # 차이가 있으면 종료 코드 1을 돌려주는 것이 정상 동작이다.
        chunks.append(run_git(["diff", "--no-index", "--", os.devnull, path], ok_codes=(0, 1)))
    return "".join(chunks)


def collect_status() -> tuple[str, list[FileChange]]:
    return parse_status(run_git(["status", "--porcelain=v1", "--branch", "-uall"]))


def collect_for_commit() -> GitChanges:
    """커밋 메시지용 변경 사항.

    스테이징된 변경이 있으면 그것만(실제로 커밋될 내용) 사용하고,
    없으면 작업 트리 변경 + 새 파일을 사용한다.
    """
    branch, files = collect_status()
    staged = run_git(["diff", "--cached"])
    if staged.strip():
        staged_files = [f for f in files if f.status[0] not in (" ", "?")]
        return GitChanges(branch, staged_files, staged, "staged (git diff --cached)")

    diff = run_git(["diff"])
    untracked = [f.path for f in files if f.status == "??"]
    diff += _untracked_diff(untracked)
    notes = []
    if files:
        notes.append("스테이징된 변경이 없어 작업 트리 기준으로 생성합니다. 커밋 전에 `git add`가 필요합니다.")
    return GitChanges(branch, files, diff, "working tree (git diff)", notes)


def collect_for_pr(base: str) -> GitChanges:
    """PR 초안용 변경 사항: base 브랜치와 현재 브랜치의 차이 + 아직 커밋 안 한 변경."""
    branch, files = collect_status()
    notes: list[str] = []
    branch_diff = ""
    if branch != base:
        try:
            branch_diff = run_git(["diff", f"{base}...HEAD"])
        except GitError:
            notes.append(f"기준 브랜치 '{base}'와 비교할 수 없어 작업 트리 변경만 사용합니다. (--base로 지정 가능)")
    else:
        notes.append(f"현재 브랜치가 기준 브랜치('{base}')와 같아 작업 트리 변경만 사용합니다.")

    working = run_git(["diff", "HEAD"], ok_codes=(0, 128)) or run_git(["diff", "--cached"])
    working += _untracked_diff([f.path for f in files if f.status == "??"])

    diff = branch_diff
    if working.strip():
        if branch_diff.strip():
            notes.append("아직 커밋하지 않은 변경도 함께 포함했습니다.")
        diff += working
    source = f"{base}...{branch} (git diff)" if branch_diff.strip() else "working tree (git diff)"

    # PR은 커밋된 파일도 대상이므로 diff 헤더에서 파일 목록을 보강한다.
    known = {f.path for f in files}
    for line in branch_diff.splitlines():
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[-1]
            if path not in known:
                files.append(FileChange(status="BR", path=path))  # BR: 브랜치에 이미 커밋됨
                known.add(path)
    return GitChanges(branch, files, diff, source, notes)
