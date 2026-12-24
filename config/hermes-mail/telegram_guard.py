"""Final Telegram payload guard, after api_kwargs/defaults, before transport.

Used by reply, clarify, streaming edits and standalone cron delivery alike.
"""

import os
import re
from html import unescape
from urllib.parse import urlsplit

URL = re.compile(r'(?i)(?:https?://|www\.)[^\s<>"\[\]]+')
BARE_DOMAIN = re.compile(
    r"(?i)\b([a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|io|dev|invalid|example))(?![a-z0-9])"
)


def defang(text):
    def replace(match):
        url = match[0]
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and parsed.hostname in {"mail.google.com", "calendar.google.com"}
            and parsed.netloc == parsed.hostname
        ):
            return url
        return re.sub(
            r"(?i)^https?:",
            lambda m: "hxxps:" if m[0].lower() == "https:" else "hxxp:",
            url,
        ).replace(".", "[.]")

    # Bare domains, emails and markdown link labels can also become previews.
    # Protect the two explicitly allowed Google hostnames before the bare pass.
    value = URL.sub(replace, text)
    return BARE_DOMAIN.sub(
        lambda m: (
            m[0]
            if m[0].lower() in {"mail.google.com", "calendar.google.com"}
            else m[0].replace(".", "[.]")
        ),
        value,
    )


def guard_payload(endpoint, data):
    if not any(
        field in data for field in ("text", "caption", "question", "explanation")
    ):
        return data
    owner = os.environ.get("MAIL_TELEGRAM_OWNER_ID", "")
    if "chat_id" in data and (not owner.isdigit() or str(data["chat_id"]) != owner):
        raise ValueError("mail bot is owner-DM only")
    for field in ("text", "caption", "question", "explanation"):
        if isinstance(data.get(field), str):
            text = data[field]
            if data.get("parse_mode") in {"MarkdownV2", "Markdown"}:
                text = re.sub(r"\\([_*\[\]()~`>#+\-=|{}.!])", r"\1", text)
            elif data.get("parse_mode") == "HTML":
                text = unescape(re.sub(r"<[^>]*>", "", text))
            data[field] = defang(text)
    # Entity URLs and URL buttons bypass the visible text. Plain text plus
    # callback buttons suffice for the mail assistant and clarify UI.
    for field in ("entities", "caption_entities"):
        data.pop(field, None)
    data["parse_mode"] = None
    markup = data.get("reply_markup")
    if markup and hasattr(markup, "to_dict"):
        markup = markup.to_dict()
    if isinstance(markup, dict) and "inline_keyboard" in markup:
        markup = dict(markup)
        markup["inline_keyboard"] = [
            [
                button
                for button in row
                if "url" not in button
                and "login_url" not in button
                and "web_app" not in button
            ]
            for row in markup["inline_keyboard"]
        ]
        data["reply_markup"] = markup
    if endpoint in {"sendMessage", "editMessageText"}:
        data["link_preview_options"] = {"is_disabled": True}
        data.pop("disable_web_page_preview", None)
    return data
