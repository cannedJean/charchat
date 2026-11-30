"""System prompts are files: character/prompts/{version}.md, one file per version, never edited after use."""
import re

from app.config import ROOT_DIR

PROMPTS_DIR = ROOT_DIR / "character" / "prompts"
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PromptNotFound(Exception):
    pass


def load_prompt(version: str) -> str:
    if not _VERSION.match(version or "") or ".." in version:
        raise PromptNotFound(version)
    path = PROMPTS_DIR / f"{version}.md"
    if not path.is_file():
        raise PromptNotFound(version)
    return path.read_text(encoding="utf-8").strip()


def prompt_exists(version: str) -> bool:
    try:
        load_prompt(version)
        return True
    except PromptNotFound:
        return False


def load_first_message(version: str) -> str | None:
    """Text under the prompt file's "## 첫 메시지" heading (shown by the chat screen), or None."""
    try:
        text = load_prompt(version)
    except PromptNotFound:
        return None
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip().startswith("첫 메시지")
            continue
        if inside:
            lines.append(line)
    found = "\n".join(lines).strip()
    return found or None
