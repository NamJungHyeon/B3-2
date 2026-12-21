import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "main.py")


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def make_repo() -> str:
    """커밋 1개가 있는 임시 Git 저장소를 만든다."""
    repo = tempfile.mkdtemp(prefix="gitgen-test-")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "tester")
    write(repo, "app.py", "def hello():\n    return 'hi'\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def write(repo: str, path: str, content: str) -> None:
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)


def run_cli(repo: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    isolated = {"AI_API_KEY", "ANTHROPIC_API_KEY", "AI_API_BASE_URL", "CODYSSEY_API_KEY", "CODYSSEY_API_BASE_URL"}
    base = {k: v for k, v in os.environ.items() if k not in isolated}
    base.update(env or {})
    return subprocess.run([sys.executable, MAIN, *args], cwd=repo, capture_output=True, text=True, env=base)
