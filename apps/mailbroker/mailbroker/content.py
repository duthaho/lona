"""Bound and annotate every untrusted text field before exposing it to Hermes."""

from __future__ import annotations

import base64
import re
import unicodedata
from html.parser import HTMLParser

HIDDEN = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f]"
)


def clean(value: str, limit=20_000) -> str:
    value = "".join(
        c for c in str(value) if unicodedata.category(c) != "Cf" and c != "\u034f"
    )
    return (
        HIDDEN.sub("", str(value))[:limit]
        .replace("<<<", "&lt;&lt;&lt;")
        .replace(">>>", "&gt;&gt;&gt;")
    )


def untrusted(value: str, kind="EMAIL", limit=20_000, source_id=None) -> dict:
    marker_id = (
        re.sub(r"[^A-Za-z0-9_-]", "", str(source_id))[:256]
        if source_id is not None
        else ""
    )
    identity = f" id={marker_id}" if marker_id else ""
    return {
        "untrusted": True,
        "text": f"<<<UNTRUSTED_{kind}{identity}>>>\n{clean(value, limit)}\n<<<END_UNTRUSTED_{kind}>>>",
    }


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.output = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = (
            tag in {"script", "style", "template", "head"}
            or "hidden" in attrs
            or attrs.get("aria-hidden") == "true"
            or re.search(
                r"(display\s*:\s*none|visibility\s*:\s*hidden)",
                attrs.get("style", ""),
                re.IGNORECASE,
            )
        )
        blocked = bool(hidden or (self.stack and self.stack[-1][1]))
        if tag not in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }:
            self.stack.append((tag, blocked))
        if not blocked and tag in {"p", "div", "br", "li"}:
            self.output.append("\n")

    def handle_endtag(self, tag):
        blocked = self.stack and self.stack[-1][1]
        if not blocked and tag == "a":
            self.output.append(" [link removed]")
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not self.stack or not self.stack[-1][1]:
            self.output.append(data)


def body_text(payload: dict, budget=20_000) -> str:
    parts = []

    def walk(part, depth=0):
        if (
            depth > 20
            or len(parts) >= 100
            or part.get("filename")
            or part.get("body", {}).get("attachmentId")
        ):
            return
        mime = part.get("mimeType")
        if mime in {"text/plain", "text/html"}:
            raw = part.get("body", {}).get("data", "")
            try:
                text = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode(
                    "utf-8", "replace"
                )
            except (ValueError, TypeError):
                text = ""
            if mime == "text/html":
                parser = PlainHTML()
                parser.feed(text)
                text = "".join(parser.output)
            parts.append(text[:budget])
        for child in part.get("parts", [])[:100]:
            walk(child, depth + 1)

    walk(payload)
    return "\n".join(parts)[:budget]


def headers(message: dict) -> dict:
    result = {}
    for field in message.get("payload", {}).get("headers", []):
        name = field.get("name", "").lower()
        # Ambiguous duplicate headers are never silently used for a reply.
        if name in result:
            result[name] += ", " + field.get("value", "")
        else:
            result[name] = field.get("value", "")
    return result


def message(message: dict, *, full=True, budget=20_000) -> dict:
    values = headers(message)
    out = {"untrusted": True, "id": message["id"], "threadId": message["threadId"]}
    for name in ("from", "to", "subject", "date"):
        out[name] = untrusted(values.get(name, ""), limit=2000, source_id=message["id"])
    out["snippet"] = untrusted(
        message.get("snippet", ""), limit=2000, source_id=message["id"]
    )
    out["labelIds"] = [clean(label, 100) for label in message.get("labelIds", [])[:100]]
    if full:
        out["body"] = untrusted(
            body_text(message.get("payload", {}), budget),
            limit=budget,
            source_id=message["id"],
        )
    return out


def event(data: dict) -> dict:
    out = {"untrusted": True, "id": data["id"]}
    for name in (
        "summary",
        "description",
        "location",
        "status",
        "htmlLink",
        "start",
        "end",
        "organizer",
        "attendees",
    ):
        if name in data:
            out[name] = wrap_fields(data[name], data["id"])
    return out


def wrap_fields(value, source_id=None):
    if isinstance(value, str):
        return untrusted(value, "CALENDAR", source_id=source_id)
    if isinstance(value, dict):
        return {
            clean(k, 100): wrap_fields(v, source_id)
            for k, v in list(value.items())[:100]
        }
    if isinstance(value, list):
        return [wrap_fields(v, source_id) for v in value[:100]]
    return value
