# 배포

> 2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입.

앱(FastAPI, 화면 포함)은 Render 무료 웹 서비스 1개, 대화 기록은 Neon Postgres에 둔다.
Render 무료 플랜은 디스크가 지워지므로 SQLite 파일에 기록을 남기면 안 된다.

## 1. Neon (지원자가 직접)

1. Neon 콘솔에서 새 프로젝트 또는 새 데이터베이스 `charchat`을 만든다.
2. 연결 문자열(`postgresql://...sslmode=require`)을 복사해 둔다. 대화창에는 붙여 넣지 않는다.
3. 표는 앱이 처음 뜰 때 만든다(`chat_sessions`, `turns`, `flags`).

## 2. Render (지원자가 직접)

GitHub 저장소가 올라간 뒤에 한다.

1. Render 대시보드 → New → Blueprint → 이 저장소 선택. `render.yaml`을 읽어 서비스 `charchat`을 만든다.
   (Blueprint 대신 New → Web Service로 만들 때는 빌드 `pip install -r requirements.txt`,
   시작 `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, 헬스 체크 `/api/health`, 환경변수 `PYTHON_VERSION=3.12.10`.)
2. 환경변수를 대시보드에 직접 넣는다.

| 이름 | 값 |
|---|---|
| `ANTHROPIC_API_KEY` | Claude API 키 |
| `DATABASE_URL` | Neon 연결 문자열 |
| `ACCESS_CODE` | 테스터에게 줄 접속 코드 |
| `PROMPT_VERSION` | `v1.md`가 커밋되기 전에는 `v0-placeholder`, 그 뒤 `v1`, 수정 후 `v2` |

선택: `CHAT_MODEL`, `JUDGE_MODEL`, `DAILY_CALL_LIMIT`(기본 400) 등은 `.env.example` 참고.

## 3. 깨우기와 확인

```powershell
.venv\Scripts\python tools\wake.py https://<서비스>.onrender.com
```

`/api/health`가 200을 줄 때까지 최대 90초 기다리고 걸린 시간을 출력한다. 면접 30분 전에 한 번 돌린다.

배포본 점검(도구가 할 때는 tester 이름 `claude-check-…`):

```powershell
.venv\Scripts\python -m tools.ui_check https://<서비스>.onrender.com --label deploy --code <접속 코드>
```

휴대폰 확인과 Neon 행 확인, 서비스 재시작 뒤 행이 남는지 확인은 지원자가 직접 한다.
