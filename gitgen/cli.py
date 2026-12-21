"""CLI 진입점: 인자 파싱 → Git 수집 → safe-mode → 프롬프트 → AI 호출 → 검증/다듬기 → 출력."""

import argparse
import sys

from . import ai_client, output, prompts, safe_mode, validator
from .ai_client import AIClient, AIError
from .convention import Convention, ConventionError
from .convention import load as load_convention
from .git_collector import GitChanges, GitError, collect_for_commit, collect_for_pr, ensure_repo_root

EFFORT_CHOICES = ("low", "medium", "high", "xhigh", "max")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    api = common.add_argument_group("AI API 옵션")
    api.add_argument("--provider", choices=tuple(ai_client.PROVIDERS),
                     help="API 제공자 (기본: CODYSSEY_API_KEY가 있으면 codyssey, 아니면 anthropic)")
    api.add_argument("--model", help="모델 ID (기본: 코디세이 claude-sonnet-4 / Anthropic claude-opus-5-5)")
    api.add_argument("--temperature", type=float, default=None,
                     help="0.0~1.0. 낮을수록 일관적, 높을수록 다양. 지원 모델에서만 전송 (예: claude-haiku-4-5)")
    api.add_argument("--max-tokens", type=int, default=ai_client.DEFAULT_MAX_TOKENS,
                     help=f"응답 최대 토큰 수 (기본: {ai_client.DEFAULT_MAX_TOKENS})")
    api.add_argument("--effort", choices=EFFORT_CHOICES, default=None,
                     help="추론 강도. 지원 모델의 기본값은 low (커밋/PR 요약은 가벼운 작업)")
    api.add_argument("--timeout", type=int, default=ai_client.DEFAULT_TIMEOUT, help="요청 제한 시간(초)")

    ctx = common.add_argument_group("입력/출력 옵션")
    ctx.add_argument("--context", "-c", default=None, help="변경 이유·요구사항 등 diff에 없는 맥락을 직접 전달")
    ctx.add_argument("--convention", default=None, help=".ai-gitgen.json 대신 사용할 컨벤션 파일 경로")
    ctx.add_argument("--no-convention", action="store_true", help="컨벤션 파일을 무시하고 기본 규칙 사용")
    ctx.add_argument("--output", "-o", default=None, help="결과를 파일로도 저장 (예: git commit -F 로 사용)")
    ctx.add_argument("--dry-run", action="store_true", help="API를 호출하지 않고 전송할 프롬프트만 출력")

    safe = common.add_argument_group("안전 모드")
    safe.add_argument("--safe-mode", action="store_true", help="민감정보 마스킹 + 민감 파일 제외 + 전송량 제한")
    safe.add_argument("--max-files", type=int, default=None,
                      help=f"safe-mode 전송 최대 파일 수 (기본: {safe_mode.DEFAULT_MAX_FILES})")
    safe.add_argument("--max-lines", type=int, default=None,
                      help=f"safe-mode 전송 최대 diff 줄 수 (기본: {safe_mode.DEFAULT_MAX_LINES})")

    parser = argparse.ArgumentParser(
        prog="python main.py",
        description="git status / git diff 를 AI에 보내 커밋 메시지와 PR 초안을 생성합니다.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("commit", parents=[common], help="커밋 메시지 생성")
    pr = sub.add_parser("pr", parents=[common], help="PR 제목/본문 초안 생성")
    pr.add_argument("--base", default="main", help="비교 기준 브랜치 (기본: main)")
    return parser


def build_policy(args: argparse.Namespace, conv: Convention) -> safe_mode.SafePolicy:
    cfg = conv.safe_mode
    policy = safe_mode.SafePolicy(enabled=args.safe_mode or bool(cfg.get("enabled", False)))
    policy.max_files = args.max_files or cfg.get("max_files", safe_mode.DEFAULT_MAX_FILES)
    policy.max_lines = args.max_lines or cfg.get("max_lines", safe_mode.DEFAULT_MAX_LINES)
    for p in cfg.get("extra_patterns", []):
        policy.patterns.append((p["name"], p["regex"]))
    policy.exclude_globs += cfg.get("exclude_globs", [])
    return policy


def prepare_diff(changes: GitChanges, policy: safe_mode.SafePolicy) -> safe_mode.SafeResult:
    result = safe_mode.apply(changes.diff, policy)
    if policy.enabled:
        output.safe(f"정책: 최대 {policy.max_files}개 파일 / {policy.max_lines}줄, 민감 패턴 {len(policy.patterns)}종 마스킹")
        if result.masked:
            detail = ", ".join(f"{k} {v}건" for k, v in result.masked.items())
            output.safe(f"마스킹 {result.masked_total}건 ({detail})")
        if result.excluded_files:
            output.safe(f"민감 파일 제외: {', '.join(result.excluded_files)}")
        if result.omitted_files:
            output.safe(f"파일 수/줄 수 제한으로 내용 미전송: {', '.join(result.omitted_files)}")
        output.safe(f"전송 diff: {result.original_lines}줄 → {result.sent_lines}줄")
    else:
        found = safe_mode.detect(changes.diff, policy.patterns)
        if found:
            detail = ", ".join(f"{k} {v}건" for k, v in found.items())
            output.warn(f"diff에서 민감정보로 보이는 패턴을 발견했습니다 ({detail}). --safe-mode 사용을 권장합니다.")
    result.diff, cut = safe_mode.hard_limit(result.diff)
    if cut:
        output.warn(f"diff가 {safe_mode.HARD_LIMIT_CHARS}자를 넘어 뒷부분을 잘랐습니다. --safe-mode 로 범위를 줄이는 것을 권장합니다.")
    return result


def make_client(args: argparse.Namespace) -> AIClient:
    provider = ai_client.select_provider(args.provider)
    model = args.model or provider.default_model
    temperature = args.temperature
    if temperature is not None and not ai_client.supports_temperature(model):
        haiku = "claude-haiku-4-5" if provider.direct_anthropic else "claude-haiku-4"
        output.warn(f"{model} 모델은 temperature를 지원하지 않아 전송하지 않습니다. (예: --model {haiku} 에서 사용)")
        temperature = None
    effort = args.effort
    if provider.direct_anthropic and ai_client.supports_effort(model):
        effort = effort or "low"
    elif effort:
        output.warn("선택한 API 제공자 또는 모델에는 effort를 전송하지 않습니다.")
        effort = None
    return AIClient(ai_client.get_api_key(provider), provider=provider, model=model, max_tokens=args.max_tokens,
                    temperature=temperature, effort=effort, timeout=args.timeout)


def generate_with_validation(client, system, user, validate, types):
    """1회 호출 → 검증. 구조 문제(섹션 누락 등)가 있을 때만 피드백을 붙여 1회 재생성한다(최대 2회 호출)."""
    output.info(f"AI API 요청 중... (model={client.model})")
    response = client.generate(system, user)
    parsed, report = validate(response.text, types)
    if report.structural:
        output.warn("형식 검증 실패 → 1회 재생성: " + "; ".join(report.structural))
        response = client.generate(system, user + prompts.retry_feedback(report.structural))
        parsed, report = validate(response.text, types)
    return parsed, report


def print_report(report: validator.Report) -> None:
    for item in report.fixed:
        output.info(f"후처리: {item}")
    for item in report.warnings:
        output.warn(item)
    for item in report.structural:
        output.warn(f"검토 필요: {item}")


def save_output(path: str | None, text: str) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
        output.info(f"결과를 {path} 에 저장했습니다.")


def run_commit(args, conv) -> int:
    changes = collect_for_commit()
    output.info(f"Git status 수집 완료: {len(changes.files)}개 파일 변경 감지")
    if changes.is_empty():
        output.info("변경 사항이 없습니다. 커밋 메시지를 생성하지 않고 종료합니다.")
        return 0
    output.info(f"Git diff 수집 완료: {changes.diff_line_count}줄 ({changes.source})")
    for note in changes.notes:
        output.info(note)

    sent = prepare_diff(changes, build_policy(args, conv))
    system = prompts.commit_system_prompt(conv)
    user = prompts.user_prompt(kind="commit", branch=changes.branch, files=changes.files, diff=sent.diff,
                               source=changes.source, context=args.context,
                               omitted_files=sent.excluded_files + sent.omitted_files)
    if args.dry_run:
        output.section("System Prompt", system)
        output.section("User Prompt", user)
        output.done("dry-run: API를 호출하지 않았습니다. (호출 0회)")
        return 0

    client = make_client(args)
    message, report = generate_with_validation(client, system, user, validator.validate_commit, conv.commit_types)
    print_report(report)
    log_usage(client)
    output.done("커밋 메시지 생성 완료")
    text = message.render()
    output.section("Commit Message", text)
    save_output(args.output, text)
    print("※ AI 초안입니다. 검토 후 적용하세요. 예) git commit -F <파일> 또는 내용을 복사해 사용")
    return 0


def run_pr(args, conv) -> int:
    changes = collect_for_pr(args.base)
    output.info(f"현재 브랜치: {changes.branch} (기준: {args.base})")
    output.info(f"Git status 수집 완료: {len(changes.files)}개 파일")
    if changes.is_empty():
        output.info("변경 사항이 없습니다. PR 초안을 생성하지 않고 종료합니다.")
        return 0
    output.info(f"Git diff 수집 완료: {changes.diff_line_count}줄 ({changes.source})")
    for note in changes.notes:
        output.info(note)

    sent = prepare_diff(changes, build_policy(args, conv))
    system = prompts.pr_system_prompt(conv)
    user = prompts.user_prompt(kind="pr", branch=changes.branch, files=changes.files, diff=sent.diff,
                               source=changes.source, context=args.context,
                               omitted_files=sent.excluded_files + sent.omitted_files)
    if args.dry_run:
        output.section("System Prompt", system)
        output.section("User Prompt", user)
        output.done("dry-run: API를 호출하지 않았습니다. (호출 0회)")
        return 0

    client = make_client(args)
    draft, report = generate_with_validation(client, system, user, validator.validate_pr, conv.commit_types)
    validator.fill_missing_pr_sections(draft, report)
    draft.checklist = conv.pr_checklist
    print_report(report)
    log_usage(client)
    output.done("PR 초안 생성 완료")
    body = draft.render_body()
    output.section("PR Title", draft.title)
    output.section("PR Body", body)
    save_output(args.output, f"{draft.title}\n\n{body}")
    print("※ AI 초안입니다. 검토 후 GitHub PR 작성 화면에 붙여넣어 사용하세요.")
    return 0


def log_usage(client: AIClient) -> None:
    u = client.usage
    output.info(f"AI API 호출 횟수: {client.call_count}회 (입력 {u['input_tokens']} / 출력 {u['output_tokens']} 토큰)")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ensure_repo_root()
        conv = load_convention(args.convention, disabled=args.no_convention)
        if conv.source:
            output.info(f"컨벤션 적용: {conv.name} ({conv.source})")
        if args.command == "commit":
            return run_commit(args, conv)
        return run_pr(args, conv)
    except AIError as exc:
        output.error(str(exc), exc.hint)
        return 1
    except (GitError, ConventionError) as exc:
        output.error(str(exc))
        return 1
    except KeyboardInterrupt:
        output.error("사용자가 중단했습니다.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
