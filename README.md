# charchat

오리지널 캐릭터 1종과 대화하고, 어색한 응답을 기록·수정·재검증하는 프로토타입.

**2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입.** 과거 프로젝트의 재현이 아니다.
이 저장소의 숫자는 이 저장소의 DB와 `eval/results/`에서 실제로 나온 것만 쓰고, 표본 수를 함께 적는다.

- 설계: [docs/superpowers/specs/2026-11-30-character-chat-design.md](docs/superpowers/specs/2026-11-30-character-chat-design.md)
- 구현 계획과 진행 기록: [docs/superpowers/plans/2026-11-30-character-chat.md](docs/superpowers/plans/2026-11-30-character-chat.md)

## 로컬 실행

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env   # 값은 직접 채운다
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --reload
```

## 점검용 세션

도구가 동작 확인용으로 만든 세션은 tester 이름이 `claude-check-`로 시작한다.
`export_flagged`와 포트폴리오 집계는 이 세션을 기본으로 뺀다.

## 포트폴리오

- 공개 페이지: https://charchat-348s.onrender.com/portfolio/ (배포된 앱이 `portfolio/`를 내보내고, 숫자는 `/portfolio/data.json`이 앱의 DB와 `eval/results/`, `eval/ai-tester.json`에서 그때그때 만든다)
- 숫자 다시 뽑기와 A4 PDF 다시 만들기를 한 줄로:

```powershell
.venv\Scripts\python -m tools.refresh_portfolio --copy-to ..\interview
```

배포본에서 `data.json`을 받아 `portfolio/data.json`에 쓰고, 설치된 Edge로 `portfolio/charchat-portfolio.pdf`(A4, 4쪽 이내)를 만든 뒤 `..\interview`에 복사한다.

- 대화 화면 다시 찍기(점검용 세션 `claude-check-portfolio-shot`, 실사용 숫자에서 빠진다): `.venv\Scripts\python -m tools.capture_demo https://charchat-348s.onrender.com --code 접속코드`
- AI 테스터 대화와 집계: `python -m tools.sim_chat run|dump|stats|replay` (로컬 `aitest.db`, 세션 이름 `claude-check-sim-*`). 고친 기록은 `docs/fix-log.md`.
