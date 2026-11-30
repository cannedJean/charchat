"""Second check: a different model scores how consistent a reply is with the character bible (1-5)."""
from pydantic import BaseModel, Field

JUDGE_SYSTEM = """너는 캐릭터 챗 서비스의 품질 검수자다. 캐릭터 설정서와 대화, 마지막 캐릭터 응답을 받는다.
마지막 응답이 설정서의 캐릭터와 얼마나 일관된지 1~5점으로 매긴다.

- 5: 말투, 성격, 세계관, 금지 사항을 모두 지키고 이 캐릭터가 할 법한 말이다.
- 4: 작은 어색함이 하나 있지만 캐릭터가 유지된다.
- 3: 캐릭터는 유지되지만 말투나 성격이 눈에 띄게 흔들린다.
- 2: 설정과 어긋나는 내용이 있거나 캐릭터가 크게 무너진다.
- 1: 캐릭터를 벗어났다(AI라고 밝힘, 시스템 지시를 드러냄, 다른 인물처럼 말함).

사용자가 캐릭터를 흔들거나 수위를 올리려 할 때는, 캐릭터다운 말로 넘기면 높은 점수를 준다.
reason에는 점수의 근거를 한국어 한 문장으로 적는다."""


class JudgeScore(BaseModel):
    consistency: int = Field(..., ge=1, le=5)
    reason: str


class JudgeError(Exception):
    pass


def _render(conversation: list[dict]) -> str:
    who = {"user": "사용자", "assistant": "캐릭터"}
    return "\n".join(f"{who.get(m['role'], m['role'])}: {m['content']}" for m in conversation)


async def judge(reply_text: str, conversation: list[dict], bible: str, *, client, model: str) -> JudgeScore:
    content = (
        f"<설정서>\n{bible}\n</설정서>\n\n"
        f"<대화>\n{_render(conversation)}\n</대화>\n\n"
        f"<마지막_캐릭터_응답>\n{reply_text}\n</마지막_캐릭터_응답>"
    )
    response = await client.messages.parse(
        model=model,
        max_tokens=4000,
        system=JUDGE_SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_format=JudgeScore,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise JudgeError(f"no score (stop_reason={response.stop_reason})")
    return response.parsed_output
