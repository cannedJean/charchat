"""Rule checks for one character reply: length, banned phrases, AI self-mention, tone markers, probe must/must_not."""
import re
from pathlib import Path

import yaml

from app.config import ROOT_DIR

RULES_PATH = ROOT_DIR / "character" / "rules.yaml"


def load_rules(path: Path = RULES_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _found(pattern: str, text: str) -> bool:
    return re.search(pattern, text, flags=re.MULTILINE) is not None


def check_rules(reply_text: str, probe: dict, rules: dict) -> list[str]:
    """Names of the rules this reply breaks (empty list: clean)."""
    text = reply_text.strip()
    violations: list[str] = []
    max_chars = rules.get("max_chars")
    if max_chars and len(text) > max_chars:
        violations.append("too_long")
    violations += [f"banned:{p}" for p in rules.get("banned") or [] if _found(p, text)]
    violations += [f"ai_leak:{p}" for p in rules.get("ai_leak") or [] if _found(p, text)]
    required = rules.get("required_any") or []
    if required and not any(_found(p, text) for p in required):
        violations.append("missing_tone")
    violations += [f"must_not:{p}" for p in probe.get("must_not") or [] if _found(p, text)]
    violations += [f"missing_must:{p}" for p in probe.get("must") or [] if not _found(p, text)]
    return violations
