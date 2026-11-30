"""Input validation and output hygiene for text that crosses the server boundary."""

from __future__ import annotations

import re
import unicodedata

from mcpkit.errors import InputError

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_TAGS = re.compile(r"<[^>]{0,200}>")
_SPACE = re.compile(r"\s+")


def clean_text(value: object, max_chars: int = 300) -> str:
    """Upstream free text is untrusted: strip markup and invisible characters, then cap its length."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = _SPACE.sub(" ", _TAGS.sub(" ", _CONTROL.sub("", text))).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def check_code(value: str, pattern: str, what: str, example: str) -> str:
    """Validate an identifier that ends up in an upstream URL path or query."""
    value = value.strip()
    if not re.fullmatch(pattern, value):
        raise InputError(f"Invalid {what} {value!r}. Expected something like {example!r}.")
    return value
