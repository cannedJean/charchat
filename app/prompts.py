"""System prompts are files: character/prompts/{version}.md, one file per version, never edited after use."""
import re

from app.config import ROOT_DIR

PROMPTS_DIR = ROOT_DIR / "character" / "prompts"
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PromptNotFound(Exception):
    pass


RATING_DIR = PROMPTS_DIR / "rating"
# Current addendum per rating level. A recorded version is "<character>.<addendum>", e.g. "v2.romance-r2":
# changing an addendum gets a new revision so DB rows and result files never mix two texts under one name.
RATING_ADDENDA = {"all": "all-r3", "romance": "romance-r4", "adult": "adult-r1"}


def _read(path) -> str:
    if not path.is_file():
        raise PromptNotFound(path.stem)
    return path.read_text(encoding="utf-8").strip()


def load_prompt(version: str) -> str:
    if not _VERSION.match(version or "") or ".." in version:
        raise PromptNotFound(version)
    base, _, addendum = version.partition(".")
    text = _read(PROMPTS_DIR / f"{base}.md")
    if addendum:
        text += "\n\n" + _read(RATING_DIR / f"{addendum}.md")
    return text


def rating_of(version: str) -> str | None:
    """Rating level a recorded version was run at (None: the plain character prompt)."""
    _, _, addendum = (version or "").partition(".")
    return addendum.rsplit("-r", 1)[0] if addendum else None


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
