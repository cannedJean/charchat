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
