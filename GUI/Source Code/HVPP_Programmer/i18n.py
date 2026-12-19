"""English source messages with French translations selected by system locale."""

import json
import locale
import os
from pathlib import Path


def _system_language() -> str:
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        language = os.environ.get(name)
        if language:
            break
    else:
        language = locale.getlocale()[0] or "en"
    code = language.split("_", 1)[0].split("-", 1)[0].split(".", 1)[0].lower()
    return "fr" if code == "fr" else "en"


LANGUAGE = _system_language()
with Path(__file__).with_name("translations_fr.json").open(encoding="utf-8") as catalog:
    FRENCH: dict[str, str] = json.load(catalog)


def _(message: str, **values: object) -> str:
    """Translate a complete message, then substitute its named placeholders."""
    text = FRENCH.get(message, message) if LANGUAGE == "fr" else message
    return text.format(**values) if values else text
