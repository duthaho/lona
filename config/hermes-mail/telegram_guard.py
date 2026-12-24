"""Text-only Telegram boundary: sanitize before extraction and before transport."""

import os
import re
from html import unescape
from urllib.parse import urlsplit

# Finite list, deliberately no wildcard get*/send*. The bot only polls and sends
# text/clarify UI. Unknown future Bot API methods require an explicit review.
ALLOWED_ENDPOINTS = frozenset(
    {
        "getMe",
        "getUpdates",
        "getWebhookInfo",
        "deleteWebhook",
        "setMyCommands",
        "getMyCommands",
        "getChat",
        "getChatMember",
        "getChatAdministrators",
        "sendMessage",
        "editMessageText",
        "sendChatAction",
        "answerCallbackQuery",
        "editMessageReplyMarkup",
        "deleteMessage",
    }
)
CHAT_ENDPOINTS = frozenset(
    {
        "getChat",
        "getChatMember",
        "getChatAdministrators",
        "sendMessage",
        "editMessageText",
        "sendChatAction",
        "editMessageReplyMarkup",
        "deleteMessage",
    }
)
URL = re.compile(r'(?i)(?:https?://|www\.)[^\s<>"\[\]]+')
BARE_DOMAIN = re.compile(
    r"(?iu)\b((?:[^\W_]|-)+(?:\.(?:[^\W_]|-)+)*\.(?:[^\W\d_]{2,63}|xn--[a-z0-9-]{2,59}))(?![\w-])"
)
MD_IMAGE = re.compile(r"!\[[^\]]*\]\((?:\\.|[^)])*\)", re.DOTALL)
REFERENCE_IMAGE = re.compile(r"!\[[^\]]*\]\[[^\]]*\]", re.DOTALL)
HTML_IMAGE = re.compile(r"<\s*img\b[^>]*>", re.IGNORECASE | re.DOTALL)
GOOGLE_HOSTS = {"mail.google.com", "calendar.google.com"}


def defang(text):
    def replace(match):
        url = match[0]
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and parsed.hostname in GOOGLE_HOSTS
            and parsed.netloc == parsed.hostname
        ):
            return url
        return re.sub(
            r"(?i)^https?:",
            lambda m: "hxxps:" if m[0].lower() == "https:" else "hxxp:",
            url,
        ).replace(".", "[.]")

    value = URL.sub(replace, text)
    return BARE_DOMAIN.sub(
        lambda m: m[0] if m[0].lower() in GOOGLE_HOSTS else m[0].replace(".", "[.]"),
        value,
    )


def sanitize_response(text):
    """Run before ANY attachment extraction; even image-only output stays text."""
    text = unescape(text)
    for pattern in (MD_IMAGE, REFERENCE_IMAGE, HTML_IMAGE):
        text = pattern.sub("[image removed]", text)
    text = re.sub(r"(?im)^\s*MEDIA:\s*\S+[^\n]*", "[attachment removed]", text)
    return defang(text)


def text_only_extract(content):
    return [], sanitize_response(content)


async def reject_media(*args, **kwargs):
    # Block at adapter entry too: otherwise catching a denied sendPhoto can
    # cause upstream to download the same URL and attempt an upload fallback.
    raise ValueError("mail bot attachments are disabled")


def guard_endpoint(endpoint, data):
    owner = os.environ.get("MAIL_TELEGRAM_OWNER_ID", "")
    if "chat_id" in data and (not owner.isdigit() or str(data["chat_id"]) != owner):
        raise ValueError("mail bot is owner-DM only")
    if endpoint not in ALLOWED_ENDPOINTS:
        raise ValueError("mail bot endpoint denied")
    if endpoint in CHAT_ENDPOINTS and "chat_id" not in data:
        raise ValueError("mail bot requires owner chat_id")


def guard_payload(endpoint, data):
    guard_endpoint(endpoint, data)
    # answerCallbackQuery can otherwise redirect a client to an arbitrary URL.
    data.pop("url", None)
    mode = data.get("parse_mode")
    for field in ("text", "caption", "question", "explanation"):
        if isinstance(data.get(field), str):
            text = data[field]
            if mode in {"MarkdownV2", "Markdown"}:
                text = re.sub(r"\\([_*\[\]()~`>#+\-=|{}.!])", r"\1", text)
            text = sanitize_response(text)
            if mode == "HTML":
                text = unescape(re.sub(r"<[^>]*>", "", text))
            data[field] = defang(text)
    for field in ("entities", "caption_entities"):
        data.pop(field, None)
    if any(field in data for field in ("text", "caption")):
        data["parse_mode"] = None
    markup = data.get("reply_markup")
    if markup and hasattr(markup, "to_dict"):
        markup = markup.to_dict()
    if isinstance(markup, dict) and "inline_keyboard" in markup:
        markup = dict(markup)
        rows = [
            [
                button
                for button in row
                if not {"url", "login_url", "web_app"} & button.keys()
            ]
            for row in markup["inline_keyboard"]
        ]
        markup["inline_keyboard"] = [row for row in rows if row]
        data["reply_markup"] = markup if markup["inline_keyboard"] else None
    if endpoint in {"sendMessage", "editMessageText"}:
        data["link_preview_options"] = {"is_disabled": True}
        data.pop("disable_web_page_preview", None)
    return data
