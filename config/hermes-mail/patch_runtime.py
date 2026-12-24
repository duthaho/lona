"""Minimal, hash-gated adapter and toolset patch for the pinned mail image."""

import hashlib
from pathlib import Path

BOT_HASH = "35a29d3356a32908414520585a90c9217055d1326ec4ecd7c723cf61ef62ae41"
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


if __name__ == "__main__":
    import telegram

    patch_file(Path(telegram.__file__).parent / "_bot.py", BOT_HASH, bot_patch)
    patch_file(Path("/opt/hermes/tools/toolsets.py"), TOOLS_HASH, tool_patch)
