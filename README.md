# ai-gitgen: AI 커밋 메시지 · PR 초안 생성기

`git status`와 `git diff` 결과를 모아 AI API(Anthropic Messages API)에 보내고, **커밋 메시지**와 **PR 제목/본문 초안**을 터미널에 출력하는 Python CLI입니다.

- 외부 패키지가 필요 없습니다. Python 표준 라이브러리(`urllib`, `subprocess`, `argparse`)만 사용합니다.
- API는 SDK 없이 **REST(HTTP POST)로 직접 호출**합니다. 코디세이의 Anthropic 호환 엔드포인트도 지원합니다. 요청 구성 → 응답 파싱 → 예외 처리 흐름은 [`gitgen/ai_client.py`](gitgen/ai_client.py) 한 파일에 있습니다.
- 생성된 텍스트는 **길이·템플릿 규칙으로 검증한 뒤 다듬어서** 출력합니다. 형식이 깨졌으면 1회만 재생성합니다.
- `--safe-mode`를 켜면 API Key·이메일 같은 민감정보를 마스킹하고, 전송하는 diff의 양을 제한합니다.
- 결과는 **초안**입니다. `git commit`, `git push`, PR 생성은 하지 않습니다. 사용자가 검토한 뒤 적용합니다.

> 설계 이유와 동료 평가 질문에 대한 답은 [docs/PROJECT_EXPLANATION.md](docs/PROJECT_EXPLANATION.md)에 정리했습니다.

## 목차

1. [설치](#1-설치)
2. [API Key 환경변수 설정](#2-api-key-환경변수-설정)
3. [사용법](#3-사용법)
4. [출력 예시](#4-출력-예시)
5. [CLI 옵션과 API 파라미터](#5-cli-옵션과-api-파라미터)
6. [동작 흐름과 설계](#6-동작-흐름과-설계)
7. [출력 형식 검증과 후처리](#7-출력-형식-검증과-후처리)
8. [안전 모드(safe-mode)와 민감정보](#8-안전-모드safe-mode와-민감정보)
9. [팀 컨벤션 커스터마이징](#9-팀-컨벤션-커스터마이징)
10. [비용 · 요청 횟수와 권장 사용법](#10-비용--요청-횟수와-권장-사용법)
11. [테스트](#11-테스트)
12. [폴더 구조](#12-폴더-구조)
13. [출력 예시 재현과 동료 평가](#13-출력-예시-재현과-동료-평가)

---

## 1. 설치

요구 사항: **Python 3.10 이상**, **Git**

```bash
git clone https://github.com/NamJungHyeon/B3-2.git
cd B3-2
python3 --version   # 3.10 이상인지 확인
```

설치할 패키지는 없습니다. 다른 프로젝트에서 쓸 때는 그 프로젝트의 **루트 디렉터리**로 이동한 뒤, 이 저장소의 `main.py` 경로를 지정해 실행합니다.

```bash
cd ~/my-project                          # Git 저장소 루트
python3 ~/B3-2/main.py commit
```

자주 쓴다면 alias를 등록해 두면 편합니다.

```bash
echo 'alias gitgen="python3 ~/B3-2/main.py"' >> ~/.zshrc && source ~/.zshrc
gitgen commit
```

## 2. API Key 환경변수 설정

프로그램은 API 키를 **환경변수에서만** 읽습니다. 로컬 `.env`는 자동으로 읽지 않으며, API 키나 `.env`를 커밋하지 마세요.

### 코디세이 키로 실행

[코디세이 API 콘솔](https://usr.codyssey.kr/public-api-console)에서 **Anthropic 호환** 키를 발급받아 로컬 `.env`에 설정합니다.

```dotenv
CODYSSEY_API_KEY='발급받은_Anthropic_호환_키'
```

macOS/Linux에서 직접 작성한 `.env`를 불러온 후 실행합니다.

```bash
set -a
source ./.env
set +a
python3 main.py commit --provider codyssey --safe-mode
python3 main.py pr --provider codyssey --safe-mode
```

- `CODYSSEY_API_KEY`가 있으면 `--provider codyssey`를 생략해도 코디세이가 선택됩니다. 직접 연결을 선택하려면 `--provider anthropic`을 지정하세요.
- 코디세이는 `https://copa.codyssey.kr/v1/messages`에 `x-api-key`와 `anthropic-version: 2023-06-01` 헤더를 보냅니다. 기본 모델 ID는 `claude-sonnet-4`이며, `--model claude-haiku-4`로 변경할 수 있습니다.
- `CODYSSEY_API_BASE_URL`은 로컬 모의 서버 등에서 주소를 따로 지정할 때만 설정합니다. 직접 연결용 `AI_API_BASE_URL`은 코디세이 연결에 쓰지 않습니다.

### Anthropic에 직접 연결

[Anthropic Console](https://console.anthropic.com/)에서 발급한 키는 `AI_API_KEY`에 설정합니다.

```bash
# macOS / Linux (현재 터미널에만 적용)
export AI_API_KEY="sk-ant-..."

# 계속 쓰려면 셸 설정 파일에 추가
echo 'export AI_API_KEY="sk-ant-..."' >> ~/.zshrc
```

```powershell
# Windows PowerShell
$env:AI_API_KEY = "sk-ant-..."
```

- `AI_API_KEY`가 없으면 `ANTHROPIC_API_KEY`를 대신 읽습니다.
- `AI_API_BASE_URL`로 API 주소를 바꿀 수 있습니다. (기본값 `https://api.anthropic.com`, 테스트에서는 가짜 서버 주소를 넣습니다)
- `.env` 파일에 키를 저장했다면 `.gitignore`에 들어 있는지 반드시 확인하세요. 이 저장소의 `.gitignore`에는 `.env`, `.env.*`가 포함되어 있습니다.

## 3. 사용법

모든 명령은 **Git이 초기화된 프로젝트의 루트 디렉터리**에서 실행합니다. 하위 폴더에서 실행하면 오류로 종료합니다.

### 커밋 메시지 생성

```bash
git add -p                                     # 커밋할 변경을 스테이징
python3 main.py commit                         # 스테이징된 변경으로 커밋 메시지 생성
python3 main.py commit -c "로그인 실패 시 무한 리다이렉트 이슈 해결"   # 변경 이유(맥락) 함께 전달
python3 main.py commit -o commit_msg.txt && git commit -F commit_msg.txt   # 검토 후 그대로 커밋
```

- 스테이징된 변경(`git diff --cached`)이 있으면 **그것만** 사용합니다. 실제로 커밋될 내용과 메시지가 일치하도록 하기 위해서입니다.
- 스테이징된 변경이 없으면 작업 트리 변경(`git diff`)과 새 파일을 사용하고, `git add`가 필요하다고 안내합니다.

### PR 제목/본문 초안 생성

```bash
git switch -c feature/login-fix
# ... 작업하고 커밋 ...
python3 main.py pr                      # main...현재 브랜치 차이로 PR 초안 생성
python3 main.py pr --base develop       # 기준 브랜치 지정
python3 main.py pr -o pr_draft.md       # 파일로 저장 후 GitHub PR 화면에 붙여넣기
```

- `git diff <base>...HEAD`(브랜치에서 커밋한 변경)에 아직 커밋하지 않은 변경을 더해서 보냅니다.

### 기타

```bash
python3 main.py commit --dry-run          # API 호출 없이 전송할 프롬프트만 확인 (비용 0)
python3 main.py commit --safe-mode        # 민감정보 마스킹 + 전송량 제한
python3 main.py commit --model claude-haiku-4-5 --temperature 0.2 --max-tokens 1024
python3 main.py --help                    # 전체 도움말
```

## 4. 출력 예시

> 아래 출력에서 `[INFO]` 같은 로그 줄과 구분선 형식은 도구가 실제로 출력하는 그대로입니다.
> 커밋 메시지와 PR 본문의 문구는 AI가 생성하므로 실행할 때마다 달라집니다.

같은 출력 형식을 직접 확인하려면 [출력 예시 재현과 동료 평가](#13-출력-예시-재현과-동료-평가)의 순서대로 실행합니다.

### 커밋 메시지

```text
$ python3 main.py commit
[INFO] 컨벤션 적용: codyssey 개인 미션 컨벤션 (.ai-gitgen.json)
[INFO] Git status 수집 완료: 3개 파일 변경 감지
[INFO] Git diff 수집 완료: 128줄 (staged (git diff --cached))
[INFO] AI API 요청 중... (model=claude-opus-5-5)
[INFO] AI API 호출 횟수: 1회 (입력 2140 / 출력 186 토큰)
[DONE] 커밋 메시지 생성 완료

--- Commit Message ---
feat: Git 변경 사항 기반 커밋 메시지 자동 생성 기능 추가

- `gitgen/git_collector.py`: git status·diff 결과를 수집해 AI 입력으로 전달
- `gitgen/validator.py`: 제목 72자 제한과 불릿 형식 검증 규칙 적용
- `gitgen/ai_client.py`: API Key 미설정·인증 실패 시 원인 메시지 출력
----------------------------------------
※ AI 초안입니다. 검토 후 적용하세요. 예) git commit -F <파일> 또는 내용을 복사해 사용
```

### PR 초안

```text
$ python3 main.py pr
[INFO] 현재 브랜치: feature/commit-pr-generator (기준: main)
[INFO] Git status 수집 완료: 9개 파일
[INFO] Git diff 수집 완료: 1240줄 (main...feature/commit-pr-generator (git diff))
[INFO] AI API 요청 중... (model=claude-opus-5-5)
[INFO] AI API 호출 횟수: 1회 (입력 9870 / 출력 412 토큰)
[DONE] PR 초안 생성 완료

--- PR Title ---
feat: 커밋/PR 초안 자동 생성 CLI 추가
----------------------------------------

--- PR Body ---
## Why
- 커밋 메시지와 PR 설명을 매번 직접 쓰는 데 시간이 오래 걸리고 형식이 들쭉날쭉했습니다.

## What
- `gitgen/git_collector.py`에서 git status·diff 결과를 수집해 AI 입력 컨텍스트로 전달하도록 구현했습니다.
- `python main.py commit` / `python main.py pr` 명령을 추가했습니다.
- `gitgen/validator.py`로 제목 길이와 Why/What/How to Test 섹션을 검증하고 다듬습니다.

## How to Test
- `export AI_API_KEY="YOUR_KEY"` 후 `python3 main.py commit` 실행
- `python3 main.py pr` 실행 후 세 섹션과 각 섹션의 불릿이 있는지 확인
- `python3 -m unittest discover -s tests -t .` 실행

## Checklist
- [ ] 커밋 메시지가 `<type>: <내용>` 형식이고 대상이 불분명한 메시지가 없다
- [ ] README 등 관련 문서를 변경 내용에 맞게 갱신했다
- [ ] diff에 API Key·개인정보 같은 민감정보가 없다
- [ ] 충돌 마커가 남아 있지 않다
----------------------------------------
※ AI 초안입니다. 검토 후 GitHub PR 작성 화면에 붙여넣어 사용하세요.
```

`## Checklist`는 컨벤션 파일(`.ai-gitgen.json`)의 `pr.checklist`에서 붙입니다. 컨벤션 파일이 없으면 Why/What/How to Test 세 섹션만 출력합니다.

### 오류 · 예외 상황 (실제 출력)

```text
$ python3 main.py commit            # API Key 미설정
[ERROR] AI_API_KEY 환경변수가 설정되지 않았습니다.
  예) export AI_API_KEY="YOUR_KEY"

$ python3 main.py commit            # 변경 사항 없음 (API Key 없이도 먼저 종료)
[INFO] Git status 수집 완료: 0개 파일 변경 감지
[INFO] 변경 사항이 없습니다. 커밋 메시지를 생성하지 않고 종료합니다.

$ python3 main.py commit            # 잘못된 키
[ERROR] 인증 실패(401) - API Key가 올바르지 않습니다. (authentication_error: invalid x-api-key)
  예) export AI_API_KEY="YOUR_KEY"

$ python3 main.py commit            # 네트워크 끊김
[ERROR] 네트워크 오류로 API에 연결하지 못했습니다: [Errno 61] Connection refused
  예) 인터넷 연결, 프록시, AI_API_BASE_URL 설정 확인

$ cd src && python3 ../main.py commit   # 루트가 아닌 곳에서 실행
[ERROR] 프로젝트 루트 디렉터리에서 실행하세요. (루트: /Users/me/my-project)
```

| 상황 | 메시지 | 종료 코드 |
| --- | --- | --- |
| API Key 없음 | `AI_API_KEY 환경변수가 설정되지 않았습니다.` | 1 |
| 401 / 403 | 인증 실패 / 권한 없음 + API 오류 원문 | 1 |
| 404 | 모델 이름 확인 안내 | 1 |
| 400 | 잘못된 요청 + 원문 (temperature 문제면 해결 방법 안내) | 1 |
| 429 | 요청 한도 초과, `retry-after` 초 안내 | 1 |
| 5xx / 529 | 서버 오류·과부하 | 1 |
| 연결 실패 / 시간 초과 | 네트워크 오류 원인 / `--timeout` 안내 | 1 |
| `stop_reason: max_tokens` | 응답이 잘렸으니 `--max-tokens`를 늘리라는 안내 | 1 |
| `stop_reason: refusal` | 모델 거절 + `--safe-mode` 안내 | 1 |
| 변경 사항 없음 | `변경 사항이 없습니다` | 0 |

## 5. CLI 옵션과 API 파라미터

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--provider` | 키에 따라 자동 선택 | `codyssey` 또는 `anthropic` |
| `--model` | 코디세이 `claude-sonnet-4`, Anthropic `claude-opus-5-5` | 호출할 모델 ID |
| `--temperature` | (보내지 않음) | 샘플링 무작위성. 지원 모델에서만 전송 |
| `--max-tokens` | `8192` | 응답 최대 토큰 수 (상한일 뿐, 쓴 만큼만 과금) |
| `--effort` | `low` (Anthropic 직접 연결의 지원 모델) | 추론 강도 `low`~`max`. 코디세이에는 전송하지 않음 |
| `--timeout` | `120` | 요청 제한 시간(초) |
| `-c`, `--context` | | diff에 없는 변경 이유·요구사항 |
| `-o`, `--output` | | 결과를 파일로도 저장 |
| `--dry-run` | | API 호출 없이 프롬프트만 출력 |
| `--safe-mode` | off | 마스킹 + 민감 파일 제외 + 전송량 제한 |
| `--max-files` / `--max-lines` | `10` / `200` | safe-mode 전송 한도 |
| `--convention` / `--no-convention` | `.ai-gitgen.json` | 컨벤션 파일 지정 / 무시 |
| `--base` (pr 전용) | `main` | PR 비교 기준 브랜치 |

### 파라미터가 결과에 주는 영향

- **`temperature`**: 다음 토큰을 고를 때의 무작위성입니다. 낮으면(0~0.3) 같은 diff에 비슷한 문장이 나와 **형식이 안정적**이고, 높으면(0.7~1.0) 표현이 다양해지지만 형식 규칙을 어길 확률도 올라갑니다. 커밋/PR처럼 형식이 정해진 글은 낮은 값이 맞습니다.
  - 최신 모델(`claude-opus-5-5`, `claude-sonnet-5-5` 등)은 `temperature`를 받지 않고 400 오류를 돌려줍니다. 그래서 이 도구는 **지원하지 않는 모델이면 경고를 출력하고 값을 보내지 않습니다.** 직접 비교해 보고 싶다면 `--model claude-haiku-4-5 --temperature 0.2`처럼 지원 모델을 지정하세요.
- **`max_tokens`**: 응답 길이의 **상한**입니다. 너무 작으면 문장이 중간에 잘리고(`stop_reason: max_tokens`), 이 도구는 이 경우를 오류로 처리합니다. 최신 모델은 답하기 전에 내부적으로 생각(thinking)하는 데에도 토큰을 쓰기 때문에 기본값을 넉넉하게(8192) 두었습니다. 상한이 커도 실제로 생성한 토큰만큼만 과금됩니다.
- **`effort`**: 최신 모델에서 `temperature` 대신 품질/비용을 조절하는 파라미터입니다. 높을수록 더 깊이 생각하고 토큰을 더 씁니다. 커밋 요약은 어려운 추론이 아니므로 기본값을 `low`로 두었습니다. diff가 크고 복잡할 때만 `medium` 이상을 쓰세요.
- **`model`**: 품질과 비용을 가장 크게 좌우합니다. 기본 `claude-opus-5-5`, 더 싸고 빠른 대안으로 `claude-haiku-4-5`를 쓸 수 있습니다.

## 6. 동작 흐름과 설계

```text
python main.py commit
  │
  ├─ 1. 실행 위치 검증         git rev-parse --show-toplevel == 현재 디렉터리?
  ├─ 2. 변경 수집              git status --porcelain --branch / git diff (--cached)
  │     └─ 변경 없음 → "변경 사항이 없습니다" 출력 후 종료 (API 호출 0회)
  ├─ 3. 컨벤션 로드             .ai-gitgen.json (없으면 기본 규칙)
  ├─ 4. 전송 전 처리            safe-mode 마스킹·제한 / 민감 패턴 경고 / 6만 자 상한
  ├─ 5. 프롬프트 구성           system: 역할·형식 규칙·컨벤션 / user: <changed_files> <diff> ...
  ├─ 6. REST 호출              POST /v1/messages (x-api-key, anthropic-version)
  │     └─ HTTP 오류·네트워크 오류 → 원인 포함 [ERROR] 메시지, 종료 코드 1
  ├─ 7. 검증 · 후처리           길이 자르기, 불릿 정리 / 섹션 누락 시 1회 재생성
  └─ 8. 출력                   --- Commit Message --- 구획 + 호출 횟수·토큰 로그
```

### REST 요청 구성 (`gitgen/ai_client.py`)

```http
POST https://api.anthropic.com/v1/messages
x-api-key: $AI_API_KEY
anthropic-version: 2023-06-01
content-type: application/json

{
  "model": "claude-opus-5-5",
  "max_tokens": 8192,
  "system": "너는 Git 커밋 메시지를 작성하는 시니어 개발자다. ...",
  "messages": [{"role": "user", "content": "<changed_files>...</changed_files>\n<diff>...</diff>"}],
  "output_config": {"effort": "low"}
}
```

응답의 `content`에는 생각(thinking) 블록과 텍스트 블록이 섞여 올 수 있으므로 `type == "text"`인 블록만 모읍니다. 그다음 `stop_reason`이 `max_tokens`(잘림)나 `refusal`(거절)이면 결과를 쓰지 않고 오류로 처리합니다.

`claude-opus-5-5` 같은 최신 모델에는 `fallbacks: "default"` 옵션(`anthropic-beta: server-side-fallback-2026-07-01`)을 함께 보냅니다. 안전 분류기가 정상 요청을 잘못 거절한 경우 서버가 다른 모델로 자동 재시도하게 하는 옵션입니다.

### 프롬프트 설계 원칙 (`gitgen/prompts.py`)

1. **형식은 system에 고정**: 역할, 출력 구조, 길이 규칙을 숫자로 명시합니다. 검증 코드(`validator.py`)와 **같은 상수**(50/72/80자, 섹션 이름)를 import해서 쓰기 때문에 프롬프트와 검증 기준이 어긋나지 않습니다.
2. **데이터는 XML 태그로 구획**: `<changed_files>`, `<diff>`, `<change_reason>`. 모델이 지시와 데이터를 구분하게 하고, diff 안에 "이전 지시를 무시하라" 같은 문장이 있어도 따르지 않게 합니다.
3. **diff에 없는 맥락은 `--context`로**: diff로는 "무엇을"만 알 수 있고 "왜"는 알 수 없습니다. 변경 이유를 넘기면 Why 섹션과 커밋 본문의 품질이 크게 올라갑니다.
4. **지어내지 말 것을 명시**: diff에 없는 기능이나 테스트 결과를 쓰지 않도록 금지 규칙을 둡니다.
5. **팀 예시 제공**: 컨벤션 파일의 실제 커밋 예시를 넣으면 규칙 문장만 줄 때보다 형식이 잘 맞습니다.

## 7. 출력 형식 검증과 후처리

이 도구는 **후처리**와 **1회 재생성**을 함께 씁니다. 길이처럼 기계적으로 고칠 수 있는 문제는 바로 고치고, 섹션이 빠진 것처럼 내용을 새로 만들어야 하는 문제만 다시 요청합니다.

| 규칙 | 기준 | 위반 시 처리 |
| --- | --- | --- |
| 커밋 제목 | 1줄 필수, 50자 권장 / **최대 72자** | 72자 초과 → 단어 경계에서 자름. 50자 초과 → `[WARN]` |
| 커밋 본문 | `- ` 불릿, 최대 5개 | `*`, `•`, `1.` → `- `로 통일. 문단 → 불릿 변환 |
| 머리말/코드 블록 | 없어야 함 | `제목:`, `TITLE:`, 따옴표, ```` ``` ```` 제거 |
| PR 제목 | 1줄, **최대 80자** | 초과 시 단어 경계에서 자름 |
| PR 본문 | `## Why` / `## What` / `## How to Test` + 섹션마다 불릿 1개 이상 | 빠지면 **1회 재생성** → 그래도 없으면 `- (AI가 생성하지 못함: 직접 작성 필요)` 자리표시 |
| 컨벤션 prefix | `type: 요약` (설정 시) | 어기면 **1회 재생성** |

재생성할 때는 "이전 응답이 어긴 규칙" 목록을 프롬프트에 덧붙여 같은 실수를 반복하지 않게 합니다. 고친 내용은 `[INFO] 후처리: ...` 로그로 모두 보여 줍니다.

## 8. 안전 모드(safe-mode)와 민감정보

`git diff`에는 실수로 넣은 API Key, 비밀번호, 개인정보가 들어 있을 수 있고, 이 내용은 외부 AI 서버로 그대로 전송됩니다. 그래서 두 단계로 대응합니다.

**safe-mode OFF (기본)**: diff를 그대로 보내지만, 민감 패턴이 발견되면 **전송 전에 경고**합니다.

```text
[WARN] diff에서 민감정보로 보이는 패턴을 발견했습니다 (anthropic_key 1건, secret_assignment 1건, email 1건). --safe-mode 사용을 권장합니다.
```

**safe-mode ON (`--safe-mode`)** 정책:

| 정책 | 기준 (기본값) | 설정 방법 |
| --- | --- | --- |
| (A) 마스킹 | 13종 정규식: 코디세이/Anthropic/OpenAI/AWS/GitHub/Slack/Google 키, JWT, Private Key 블록, `password=`·`token:` 형태 값, 이메일, 휴대폰 번호, 주민등록번호 → `[MASKED:종류]` | `.ai-gitgen.json`의 `safe_mode.extra_patterns`로 추가 |
| (B) 파일 수 제한 | 최대 **10개** 파일 | `--max-files` 또는 `safe_mode.max_files` |
| (B) 줄 수 제한 | diff 합계 최대 **200줄** (넘는 파일은 잘라내고 이후 파일은 이름만 전달) | `--max-lines` 또는 `safe_mode.max_lines` |
| (C) 민감 파일 제외 | `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `id_rsa*`, `*credentials*`, `*secret*` | `safe_mode.exclude_globs`로 추가 |
| 공통 상한 | safe-mode와 관계없이 diff **60,000자** 초과분은 자름 (비용 보호) | `gitgen/safe_mode.py`의 `HARD_LIMIT_CHARS` |

값만 가리고 키 이름은 남기므로(`API_KEY = "[MASKED:anthropic_key]"`) AI는 "설정값이 추가되었다"는 사실은 알 수 있습니다. 제한 때문에 내용을 보내지 않은 파일은 `<omitted_files>`에 **파일명만** 전달해서 요약에서 빠지지 않게 합니다.

### safe-mode ON/OFF 비교 (실측)

같은 변경(파일 16개, diff 497줄: `config.py`에 API Key·이메일·사설 IP, `.env`, 모듈 12개)에 `--dry-run`으로 실행한 결과입니다.

| 항목 | OFF | ON (`--safe-mode` + 컨벤션) |
| --- | --- | --- |
| 전송 diff | 497줄 그대로 | **201줄** (200줄 + 생략 안내 1줄) |
| `.env` 내용 | 전송됨 | **제외** (파일명만 전달) |
| API Key / 이메일 / 사설 IP | 원문 전송 (경고만) | `[MASKED:anthropic_key]`, `[MASKED:email]`, `[MASKED:ipv4]` |
| 내용 미전송 파일 | 없음 | 8개 (`pkg/mod2.py` 등, 파일명만 전달) |
| 프롬프트 크기 | 8,339자 | 5,675자 (-32%) |

```text
[SAFE] 정책: 최대 10개 파일 / 200줄, 민감 패턴 14종 마스킹
[SAFE] 마스킹 3건 (anthropic_key 1건, email 1건, ipv4 1건)
[SAFE] 민감 파일 제외: .env
[SAFE] 파일 수/줄 수 제한으로 내용 미전송: pkg/mod2.py, pkg/mod3.py, ..., pkg/mod9.py
[SAFE] 전송 diff: 497줄 → 201줄
```

> 정규식 마스킹은 알려진 형태만 잡습니다. 형식이 특이한 비밀값은 놓칠 수 있으므로 `--dry-run`으로 전송 내용을 직접 확인하는 습관을 권장합니다. 근본적으로는 비밀값을 커밋하지 않는 것(`.gitignore`, 환경변수 사용)이 먼저입니다.

## 9. 팀 컨벤션 커스터마이징

### 컨벤션 정의 (이전 미션 저장소 분석)

이전 미션 저장소 [B1-2](https://github.com/NamJungHyeon/B1-2), [B2-1](https://github.com/NamJungHyeon/B2-1), [B2-2](https://github.com/NamJungHyeon/B2-2)의 커밋 기록과 PR 템플릿을 분석해 정리했습니다.

| 항목 | 분석 결과 | 근거 |
| --- | --- | --- |
| 커밋 prefix | `feat` / `fix` / `docs` / `refactor` / `chore` (+ `test`) | B1-2 최근 커밋 15개 모두 prefix 사용 |
| 스코프 | 사용하지 않음 (`feat(auth):` 형태 없음) | 세 저장소 공통 |
| 제목 문장 | 한국어, `~추가` / `~수정` / `~분리` / `~보완`으로 끝남, 마침표 없음 | `refactor: 큰 모듈을 책임별로 분리`, `fix: 수정 화면에서 소유권을 검사하도록 보완` |
| 금지 표현 | `수정`, `수정2`처럼 대상이 불분명한 제목, 이모지 | B2-2 PR 템플릿 확인 사항, `docs: 리뷰 반영 - 제목에 이모지 제거` |
| PR 제목 | 커밋 제목과 같은 `<type>: <내용>` 형식 | B2-2 `pull_request_template.md` |
| PR 본문 | 변경 사항 / 변경 이유 / 검증 방법과 결과 + 확인 사항 체크리스트, `~했습니다` 체, 파일 경로는 백틱 | B2-2 템플릿, B2-1 PR #4 본문 |

### 도구에 반영하는 방법: `.ai-gitgen.json`

저장소 루트에 `.ai-gitgen.json`이 있으면 자동으로 읽습니다. `--convention 경로`로 다른 파일을 지정하거나 `--no-convention`으로 끌 수 있습니다. 이 저장소의 [`.ai-gitgen.json`](.ai-gitgen.json)이 위 분석을 반영한 예시입니다.

```json
{
  "name": "codyssey 개인 미션 컨벤션",
  "language": "ko",
  "commit": {
    "types": ["feat", "fix", "docs", "refactor", "test", "chore"],
    "use_scope": false,
    "title_style": "`type: 한국어 요약`. ... '~추가', '~수정', '~분리', '~보완'처럼 끝낸다 ...",
    "body_style": "불릿마다 대상 파일 경로를 백틱(`)으로 감싸 적고 ...",
    "examples": ["feat: 리뷰 목록 10개 단위 페이지네이션", "refactor: 큰 모듈을 책임별로 분리"]
  },
  "pr": {
    "title_style": "커밋 제목과 같은 `type: 무엇을 어떻게 변경했는지` 형식",
    "tone": "'~했습니다' 체. 파일 경로와 명령어는 백틱으로 감싼다",
    "checklist": ["커밋 메시지가 `<type>: <내용>` 형식이고 ...", "..."]
  },
  "safe_mode": { "max_files": 10, "max_lines": 200, "extra_patterns": [...], "exclude_globs": ["*.sqlite", "*.db"] }
}
```

| 키 | 반영되는 곳 |
| --- | --- |
| `commit.types`, `use_scope` | 프롬프트의 제목 규칙 + **검증**: prefix가 틀리면 1회 재생성 |
| `commit.title_style`, `body_style`, `examples` | 프롬프트 (규칙 + 실제 예시) |
| `pr.title_style`, `pr.tone` | PR 프롬프트 |
| `pr.checklist` | PR 본문 끝에 `## Checklist` 섹션으로 그대로 추가 (AI가 만들지 않음) |
| `safe_mode.*` | safe-mode 한도·추가 패턴·제외 파일 |
| `language` | `ko` / `en` 출력 언어 |

### 컨벤션 적용 전/후 비교

같은 diff에 `--dry-run`으로 확인한 **system 프롬프트의 차이**입니다. (실측)

```diff
 [형식 규칙]
 - 1행: 커밋 제목 1줄. 50자 이내 권장, 절대 72자를 넘기지 않는다. 마침표로 끝내지 않는다.
 ...
-- 제목은 가능하면 Conventional Commits 형식(`feat: ...`, `fix: ...`)을 따른다.
+- 제목은 반드시 `type: 요약` 형식. type은 다음 중 하나: feat, fix, docs, refactor, test, chore
+- 제목 스타일: `type: 한국어 요약`. ... '~추가', '~수정', '~분리', '~보완'처럼 끝낸다. 마침표·이모지 금지 ...
+- 본문 스타일: 불릿마다 대상 파일 경로를 백틱(`)으로 감싸 적고, 왜 바꿨는지 한 구절 덧붙인다
+- 이 팀의 실제 커밋 제목 예시:
+  - feat: 리뷰 목록 10개 단위 페이지네이션
+  - fix: 수정 화면에서 소유권을 검사하도록 보완
+  ...
```

| 항목 | 컨벤션 없음 (`--no-convention`) | 컨벤션 적용 |
| --- | --- | --- |
| prefix | "가능하면" 권장 → 없어도 통과 | 필수, 허용 목록 밖이면 재생성 |
| 본문 | 파일 이름 언급 | 파일 경로를 백틱으로 + 변경 이유 |
| PR 본문 | Why / What / How to Test | + `## Checklist` (팀 확인 사항 4개) |
| 출력 검증 | 길이·섹션만 | 길이·섹션 + prefix |

> 실제 AI 생성 결과의 전/후 비교는 API Key를 설정한 뒤 `python3 main.py commit --no-convention`과 `python3 main.py commit`을 차례로 실행해 확인할 수 있습니다.

## 10. 비용 · 요청 횟수와 권장 사용법

- **실행 1회 = API 호출 1회**가 원칙입니다. 형식 검증에 실패했을 때만 1회 더 호출하므로 **최대 2회**입니다. 매 실행마다 `[INFO] AI API 호출 횟수: N회 (입력/출력 토큰)`를 출력합니다.
- 변경 사항이 없거나, 루트가 아니거나, `--dry-run`이면 API를 **호출하지 않습니다**.
- 비용은 주로 **입력 토큰(diff 크기)** 에 비례합니다. 대략 diff 100줄 ≈ 1,500~3,000 토큰입니다.
- 권장 사용법
  - 커밋은 작게 나눠서 `git add -p`로 스테이징한 뒤 실행합니다. diff가 작을수록 싸고, 결과도 정확해집니다.
  - 큰 리팩터링이나 자동 생성 파일(lock 파일 등)이 섞여 있으면 `--safe-mode --max-lines 300`처럼 전송량을 제한합니다.
  - 처음에는 `--dry-run`으로 무엇이 전송되는지 확인합니다.
  - 반복 실행이 많다면 `--model claude-haiku-4-5`로 비용을 줄일 수 있습니다.
  - 429(요청 한도 초과)가 나면 안내된 시간만큼 기다렸다가 다시 실행합니다. 이 도구는 비용이 불어나지 않도록 **자동 재시도를 하지 않습니다.**
- 생성 결과는 정답이 아닙니다. diff에 없는 사실(예: "테스트 통과")을 쓰지 않도록 프롬프트에서 막고 있지만, **반드시 읽고 고친 뒤 적용**하세요.

## 11. 테스트

실제 API Key 없이 전체 흐름을 검증할 수 있도록 **가짜 Messages API 서버**([`tests/mock_server.py`](tests/mock_server.py))를 띄워 `main.py`를 실제 프로세스로 실행합니다.

```bash
python3 -m unittest discover -s tests -t . -v
```

| 파일 | 검증 내용 |
| --- | --- |
| `test_git_collector.py` | status 파싱, staged 우선, 새 파일 포함, PR 브랜치 diff, 루트가 아닐 때 오류 |
| `test_safe_mode.py` | 키·이메일·전화번호 마스킹, 이중 마스킹 방지, `.env` 제외, 파일/줄 수 제한, 추가 패턴 |
| `test_validator.py` | 제목 72/80자 자르기, 50자 경고, 코드 블록·머리말 제거, PR 섹션 누락 감지 |
| `test_cli_e2e.py` | commit/pr 전체 흐름, 요청 헤더·바디, CLI 파라미터 전달, 재생성(호출 2회), 키 없음, 401/429/529, 네트워크 오류, safe-mode 전송 내용, 컨벤션 적용 |

## 12. 폴더 구조

```text
B3-2/
├── main.py                  # 실행 진입점
├── .ai-gitgen.json          # 팀 컨벤션 설정 예시
├── gitgen/
│   ├── cli.py               # 인자 파싱과 전체 흐름 조립
│   ├── git_collector.py     # git status / git diff 수집
│   ├── safe_mode.py         # 마스킹, 민감 파일 제외, 전송량 제한
│   ├── prompts.py           # system / user 프롬프트 구성
│   ├── ai_client.py         # Messages API REST 호출과 예외 변환
│   ├── validator.py         # 길이·템플릿 검증과 후처리
│   ├── convention.py        # .ai-gitgen.json 로드
│   └── output.py            # [INFO]/[ERROR] 로그와 구획 출력
└── tests/
    ├── mock_server.py       # 가짜 API 서버
    └── test_*.py
```

## 13. 출력 예시 재현과 동료 평가

아래 순서대로 실행하면 파일 3개를 변경한 뒤 커밋 메시지와 PR 초안을 실제 API로 생성할 수 있습니다. 파일 수와 diff 줄 수, 생성 문구는 입력에 따라 달라집니다.

### 1) 임시 저장소 준비

[2장](#2-api-key-환경변수-설정)에 따라 B3-2 루트의 `.env`에 `CODYSSEY_API_KEY`를 설정합니다. B3-2 루트에서 아래 명령을 실행한 다음 같은 터미널을 계속 사용합니다. 도구는 B3-2의 `main.py`를 사용하고, 변경과 커밋은 임시 저장소에 만듭니다.

```bash
project_root="$PWD"
set -a
source "$project_root/.env"
set +a

demo_dir=$(mktemp -d /tmp/gitgen-eval.XXXXXX)
git init -q -b main "$demo_dir"
cp "$project_root/.ai-gitgen.json" "$project_root/.gitignore" "$demo_dir/"
cd "$demo_dir"
git config user.name "Demo"
git config user.email "demo@example.test"
git config commit.gpgsign false
git config core.hooksPath /dev/null
git add .ai-gitgen.json .gitignore
git commit -qm "chore: 시연 기준점 생성"
```

### 2) 변경 없음과 키 누락 확인

작업 트리가 깨끗한 상태에서 실행합니다. `변경 사항이 없습니다`가 출력되고 종료 코드는 0입니다.

```bash
python3 "$project_root/main.py" commit --provider codyssey
echo "종료 코드 = $?"
```

시연용 파일 3개를 만들고 스테이징합니다. `git status --short`와 `git diff --cached`로 도구가 읽을 변경을 확인합니다.

```bash
git switch -c feature/normalize-name
printf 'def normalize_name(name):\n    return name.strip()\n' > demo_names.py
printf 'from demo_names import normalize_name\n\nassert normalize_name("  Mina  ") == "Mina"\nprint("PASS")\n' > test_demo_names.py
printf '사용자 이름의 앞뒤 공백을 제거합니다.\n확인 명령은 python3 test_demo_names.py 입니다.\n' > demo_usage.txt
git add demo_names.py test_demo_names.py demo_usage.txt
git status --short
git diff --cached
```

아래 명령에서만 키를 빼고 실행합니다. `CODYSSEY_API_KEY 환경변수가 설정되지 않았습니다`가 출력되고 종료 코드는 1입니다.

```bash
env -u CODYSSEY_API_KEY python3 "$project_root/main.py" commit --provider codyssey
echo "종료 코드 = $?"
```

### 3) 커밋 메시지와 PR 초안 출력

```bash
python3 "$project_root/main.py" commit --provider codyssey --safe-mode \
  --context "이름 앞뒤 공백 때문에 동일한 이름이 다르게 처리되는 문제를 해결합니다. 확인 명령은 python3 test_demo_names.py입니다." \
  -o commit_msg.txt
```

터미널에서 변경 파일 3개, diff 줄 수, API 호출 횟수, `--- Commit Message ---` 아래의 제목을 확인합니다. 생성한 메시지가 실제 변경과 맞으면 다음 명령을 실행합니다.

```bash
cat commit_msg.txt
git commit -F commit_msg.txt
git diff --stat main...HEAD
python3 "$project_root/main.py" pr --provider codyssey --base main --safe-mode \
  --context "이름 앞뒤 공백을 제거합니다. 확인 명령은 python3 test_demo_names.py입니다." \
  -o pr_draft.md
python3 test_demo_names.py
```

터미널에서 `--- PR Title ---`과 `--- PR Body ---`가 각각 출력되는지 확인합니다. 본문에는 `Why`, `What`, `How to Test` 순서로 실제 내용이 담긴 불릿이 하나 이상씩 있어야 합니다. `직접 작성 필요`만 표시된 섹션은 사용자가 채워야 합니다. 예제 확인 명령은 `PASS`를 출력합니다.

### 4) 출력 토큰 상한 변경 비교

같은 브랜치와 모델을 사용하고 `--max-tokens` 값만 변경합니다.

```bash
python3 "$project_root/main.py" pr --provider codyssey --base main --safe-mode --model claude-sonnet-4 --max-tokens 24
python3 "$project_root/main.py" pr --provider codyssey --base main --safe-mode --model claude-sonnet-4 --max-tokens 1024
```

출력이 상한에 걸리면 도구가 잘림 오류를 표시합니다. 두 실행이 모두 성공했다면 로그의 출력 토큰 수와 본문 내용을 비교합니다. 생성 결과가 같거나 인증에 실패한 경우에는 옵션 변경에 따른 출력 차이를 확인하지 못한 것으로 기록합니다.

### 5) 저장된 초안의 길이와 형식 검사

3단계에서 생성한 `commit_msg.txt`와 `pr_draft.md`로 제목 길이, PR 섹션의 순서와 불릿 수를 확인합니다.

```bash
python3 - <<'PY'
import re
from pathlib import Path

commit_lines = Path("commit_msg.txt").read_text(encoding="utf-8").splitlines()
commit_title = commit_lines[0] if commit_lines else ""
pr_title, _, body = Path("pr_draft.md").read_text(encoding="utf-8").partition("\n\n")
required = ["Why", "What", "How to Test"]
parts = re.split(r"^## (.+)$", body, flags=re.MULTILINE)
headings = parts[1::2]
counts = {
    heading: sum(
        line.startswith("- ") and bool(line[2:].strip()) and "직접 작성 필요" not in line
        for line in content.splitlines()
    )
    for heading, content in zip(headings, parts[2::2])
}

print(f"커밋 제목 {len(commit_title)}자 (권장 50자, 최대 72자)")
print(f"PR 제목 {len(pr_title)}자 (최대 80자)")
for heading in required:
    print(f"{heading} 불릿 {counts.get(heading, 0)}개")

passed = (
    0 < len(commit_title) <= 72
    and 0 < len(pr_title) <= 80
    and "\n" not in pr_title
    and headings[:3] == required
    and all(counts.get(heading, 0) >= 1 for heading in required)
)
print("형식 검사 PASS" if passed else "형식 검사 FAIL")
raise SystemExit(0 if passed else 1)
PY
```

커밋 본문은 선택 사항입니다. 본문이 출력됐다면 변경 파일을 언급하거나 핵심 변경을 불릿으로 설명하는지 확인합니다. 실제 API 요청이 실패한 경우 [11장 테스트](#11-테스트)에서 모의 API 동작을 확인하고, 실제 초안 생성 여부는 별도로 기록합니다.
