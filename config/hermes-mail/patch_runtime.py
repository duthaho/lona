"""Minimal, hash-gated adapter and toolset patch for the pinned mail image."""

import hashlib
from pathlib import Path

BOT_HASH = "35a29d3356a32908414520585a90c9217055d1326ec4ecd7c723cf61ef62ae41"
BASE_HASH = "51bc2d1f26c7cc94c184a83c0551f1c5fa0e03da6dc2d33cf817d617ef642d8d"
ADAPTER_HASH = "8d7b2d590f2701dc8aa9fc0d20df8e12f3de9e154d936a76dc9f411b4103a36e"
TOOLS_HASH = "a9fb676bacab732fa3a054be37add5cf67ce2aa96ce025d29e9ffbb9c50d9304"


def patch_file(path, digest, change):
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != digest:
        raise SystemExit(
            "Mail runtime upstream changed; review patch and rerun H1-H7 before upgrade."
        )
    path.write_text(change(source.decode()))


def bot_patch(text):
    needle = "        return await self._do_post(\n"
    if text.count(needle) != 1:
        raise SystemExit("Unexpected Telegram transport layout")
    early = "        # Insert is in-place, so no return value for data\n"
    if text.count(early) != 1:
        raise SystemExit("Unexpected Telegram default handling")
    text = text.replace(
        early,
        "        from lona_mail_telegram_guard import guard_endpoint\n        guard_endpoint(endpoint, data)\n\n"
        + early,
    )
    return text.replace(
        needle,
        "        from lona_mail_telegram_guard import guard_payload\n        data = guard_payload(endpoint, data)\n\n"
        + needle,
    )


def tool_patch(text):
    return (
        text
        + """
# Lona mail gateway: fixed, per-platform capabilities. No generic MCP merge.
TOOLSETS['mail-reads'] = _ts('Bounded mail/calendar reads', [
    'mcp__mailbroker__mail_search', 'mcp__mailbroker__mail_get_message',
    'mcp__mailbroker__mail_get_thread', 'mcp__mailbroker__cal_list_events',
    'mcp__mailbroker__cal_get_event'])
TOOLSETS['mail-draft'] = _ts('Owner-requested draft only', ['mcp__mailbroker__mail_create_draft'])
"""
    )


def base_patch(text):
    return (
        text
        + """
# Lona mail is text-only, before any URL or local-file staging can happen.
from lona_mail_telegram_guard import text_only_extract as _lona_mail_extract
for _lona_method in ('extract_media', 'extract_images', 'extract_local_files'):
    if not hasattr(BasePlatformAdapter, _lona_method):
        raise RuntimeError('mail extraction boundary changed')
    setattr(BasePlatformAdapter, _lona_method, staticmethod(_lona_mail_extract))
"""
    )


def adapter_patch(text):
    return (
        text
        + """
# Also prevent direct/native media methods from downloading fallback URLs.
from lona_mail_telegram_guard import reject_media as _lona_mail_reject_media
for _lona_method in ('send_image', 'send_animation', 'send_multiple_images',
                     'send_image_file', 'send_voice', 'send_video', 'send_document'):
    if not hasattr(TelegramAdapter, _lona_method):
        raise RuntimeError('mail media boundary changed')
    setattr(TelegramAdapter, _lona_method, _lona_mail_reject_media)
"""
    )


if __name__ == "__main__":
    import telegram

    patch_file(Path(telegram.__file__).parent / "_bot.py", BOT_HASH, bot_patch)
    patch_file(Path("/opt/hermes/tools/toolsets.py"), TOOLS_HASH, tool_patch)
    patch_file(Path("/opt/hermes/gateway/platforms/base.py"), BASE_HASH, base_patch)
    patch_file(
        Path("/opt/hermes/plugins/platforms/telegram/adapter.py"),
        ADAPTER_HASH,
        adapter_patch,
    )
