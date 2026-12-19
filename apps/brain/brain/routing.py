"""Shared classification of explicit brain input, independent of reply lookup."""

import re


def explicit_brain_input(text: str, *, voice: bool = False) -> bool:
    text = text.strip()
    return bool(
        voice
        or re.fullmatch(r"https?://\S+", text, re.IGNORECASE)
        or re.match(r"(?i)^(note:|learned:|ask:|evidence:|/b(?:\s|$)|[✅❌]\s+)", text)
    )
