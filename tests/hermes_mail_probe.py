"""H1-H7 offline image gate. Also executed before enabling/updating mail."""

import asyncio
import contextlib
import io
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

OPS = {
    "mail_search",
    "mail_get_message",
    "mail_get_thread",
    "mail_create_draft",
    "cal_list_events",
    "cal_get_event",
}


def check(home):
    cfg = yaml.safe_load((home / "config.yaml").read_text())
    from tools.mcp.schema import mcp_prefixed_tool_name
    from tools.toolsets import _get_platform_tools, _select_tool_names

    names = {mcp_prefixed_tool_name("mailbroker", op) for op in OPS}
    for platform, expected in [
        ("telegram", names | {"clarify", "session_search"}),
        ("cron", names - {mcp_prefixed_tool_name("mailbroker", "mail_create_draft")}),
    ]:
        actual = _select_tool_names(
            list(_get_platform_tools(cfg, platform)), None, True
        )
        assert actual == expected, (
            platform,
            sorted(actual - expected),
            sorted(expected - actual),
        )
    mcp_probe(cfg, names)
    print("H1/H2 exact tool sets: telegram=8 cron=5; no execution or delegation tools")
    assert cfg["multiplex_profiles"] is False and not cfg.get("profile_routes")
    assert cfg["fallback_providers"] == []
    assert "openrouter" not in json.dumps(cfg).lower()
    assert cfg["model"]["provider"] == "openai-codex"
    from hermes_cli.config import load_config

    resolved = load_config()

    def provider_values(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "provider":
                    yield item
                yield from provider_values(item)
        elif isinstance(value, list):
            for item in value:
                yield from provider_values(item)

    assert "openrouter" not in set(provider_values(resolved))
    assert resolved.get("auxiliary", {}).get("openrouter_model", "") == ""
    assert not resolved["fallback_providers"]
    assert not resolved["moa"]["enabled"]
    assert (
        not cfg["memory"]["memory_enabled"]
        and not cfg["memory"]["user_profile_enabled"]
    )
    assert (
        not cfg["curator"]["enabled"]
        and not cfg["dashboard"]["enabled"]
        and not cfg["api_server"]["enabled"]
    )
    assert not list((home / "profiles").glob("*")) and not list(
        (home / "skills").glob("*")
    )
    assert set(cfg["mcp_servers"]) == {"mailbroker"}
    assert set(cfg["mcp_servers"]["mailbroker"]["tools"]["include"]) == OPS
    assert cfg["platforms"]["telegram"]["extra"]["group_policy"] == "disabled"
    assert cfg["platforms"]["telegram"]["extra"]["disable_link_previews"] is True
    assert cfg["unauthorized_dm_behavior"] == "ignore"
    print("H4/H5 isolated config, Codex only, memory off, groups disabled")
    from hermes_cli.approvals_test import approvals_test_command

    for pattern, rule in cfg["approvals"]["tools"].items():
        name = pattern.replace("*", "x")
        args = SimpleNamespace(
            command_words=[], tool=name, tool_args="{}", env_type="local", json=True
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            rc = approvals_test_command(args)
        assert rc == (3 if rule == "deny" else 0), (pattern, output.getvalue())
    for name in names:
        args = SimpleNamespace(
            command_words=[], tool=name, tool_args="{}", env_type="local", json=True
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            assert approvals_test_command(args) == 0, output.getvalue()
    print("H3 real approvals handler: six allowed names and every deny pattern pass")
    asyncio.run(telegram_probe())


def mcp_probe(cfg, expected):
    from tools.mcp.manager import register_mcp_servers
    from tools.mcp.runtime import shutdown_mcp_servers

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = value.get("method")
            if method == "initialize":
                result = {
                    "protocolVersion": value["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fixture", "version": "1"},
                }
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": op,
                            "description": "fixture",
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                        for op in sorted(OPS)
                    ]
                }
            elif method.startswith("notifications/"):
                self.send_response(202)
                self.end_headers()
                return
            else:
                result = {}
            body = json.dumps(
                {"jsonrpc": "2.0", "id": value.get("id"), "result": result}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.send_response(405)
            self.end_headers()

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=http.serve_forever)
    worker.start()
    try:
        server = dict(cfg["mcp_servers"]["mailbroker"])
        server["url"] = "http://127.0.0.1:" + str(http.server_port) + "/mcp"
        server["headers"] = {"Authorization": "Bearer offline-fixture"}
        registered = register_mcp_servers({"mailbroker": server})
        assert set(registered) == expected, registered
        print("H1 MCP discovery: six real registered names, include policy verified")
    finally:
        shutdown_mcp_servers()
        http.shutdown()
        worker.join()
        http.server_close()


async def telegram_probe():
    from telegram import Bot

    recorded = []
    owner = int(os.environ["MAIL_TELEGRAM_OWNER_ID"])

    class FakeBot(Bot):
        async def _do_post(self, endpoint, data, **kwargs):
            recorded.append((endpoint, data))
            return {
                "message_id": 1,
                "date": 1,
                "chat": {"id": owner, "type": "private"},
                "text": data.get("text", ""),
            }

    bot = FakeBot("123456:TEST_ONLY_NOT_A_LIVE_BOT")
    # All three routes use the actual patched PTB transport; overrides cannot
    # re-enable previews, entities or external destinations at this final boundary.
    text = "https://example.invalid/?otp=canary and https://mail.google.com/mail/u/0/#drafts"
    from gateway.config import PlatformConfig
    from plugins.platforms.telegram import standalone
    from plugins.platforms.telegram.adapter import TelegramAdapter

    adapter = TelegramAdapter(
        PlatformConfig(
            enabled=True, extra={"disable_link_previews": True, "rich_messages": False}
        )
    )
    adapter._bot = bot
    for route in ("reply", "clarify", "cron"):
        if route == "reply":
            result = await adapter.send(str(owner), text)
            assert result.success, result
        elif route == "clarify":
            result = await adapter.send_clarify(
                str(owner), text, ["yes", "no"], "fixture", "fixture-session"
            )
            assert result.success, result
        else:
            with patch.object(standalone, "_telegram_bot", return_value=bot):
                result = await standalone._send_telegram(
                    "123456:TEST",
                    str(owner),
                    text,
                    disable_link_previews=True,
                    extra={"rich_messages": False},
                )
            assert result.get("success"), result
        _endpoint, data = recorded[-1]
        assert data["link_preview_options"] == {"is_disabled": True}, route
        assert "https://example.invalid" not in data["text"]
        assert "hxxps://example[.]invalid" in data["text"]
        assert "https://mail.google.com/" in data["text"]
    for chat in (owner + 1, -owner):
        before = len(recorded)
        try:
            await bot.send_message(chat, text)
        except ValueError:
            pass
        else:
            raise AssertionError("nonowner destination accepted")
        assert len(recorded) == before
    await media_probe(adapter, bot, recorded, owner)
    print(
        "H7 final Bot API payloads: endpoint allowlist, previews disabled, URLs defanged, owner DM only; no media or external fetch"
    )


async def media_probe(adapter, bot, recorded, owner):
    import httpx
    from gateway.config import Platform
    from gateway.platforms.event import MessageEvent
    from gateway.run_notifications import GatewayNotificationsMixin
    from gateway.session import SessionSource
    from lona_mail_telegram_guard import (
        ALLOWED_ENDPOINTS,
        CHAT_ENDPOINTS,
        defang,
        guard_payload,
    )
    from telegram import InputFile

    image_url = "https://example.invalid/p.png?otp=canary"
    media_endpoints = (
        "sendPhoto",
        "sendAnimation",
        "sendDocument",
        "sendVideo",
        "sendAudio",
        "sendVoice",
        "sendSticker",
        "sendMediaGroup",
        "editMessageMedia",
        "copyMessage",
        "forwardMessage",
        "sendPaidMedia",
        "getFutureEndpoint",
    )
    for endpoint in media_endpoints:
        for payload in (
            {"photo": image_url},
            {"media": [{"type": "photo", "media": image_url, "thumbnail": image_url}]},
            {"photo": InputFile(b"fixture"), "thumbnail": image_url},
        ):
            before = len(recorded)
            for chat in (owner, owner + 1, -owner):
                try:
                    await bot._post(endpoint, {"chat_id": chat, **payload})
                except ValueError:
                    pass
                else:
                    raise AssertionError(("media endpoint accepted", endpoint, chat))
            assert len(recorded) == before
    # Even no-text control/read payloads must stay in the owner DM.
    for endpoint in ALLOWED_ENDPOINTS:
        try:
            guard_payload(endpoint, {"chat_id": owner + 1})
        except ValueError:
            pass
        else:
            raise AssertionError(("nonowner accepted", endpoint))
    for endpoint in CHAT_ENDPOINTS:
        try:
            guard_payload(endpoint, {})
        except ValueError:
            pass
        else:
            raise AssertionError(("missing owner accepted", endpoint))
    for host in (
        "attacker.xyz",
        "attacker.technology",
        "attacker.online",
        "attacker.xn--p1ai",
        "attacker.测试",
        "mail.google.com.evil",
    ):
        assert host not in defang(host + "/?otp=canary"), host
    assert (
        defang("https://mail.google.com https://calendar.google.com")
        == "https://mail.google.com https://calendar.google.com"
    )

    network = []

    def no_sync_request(*args, **kwargs):
        network.append("request")
        raise AssertionError("mail output attempted an external request")

    async def no_async_request(*args, **kwargs):
        return no_sync_request(*args, **kwargs)

    source = SessionSource(
        platform=Platform.TELEGRAM, chat_id=str(owner), user_id=str(owner)
    )
    event = MessageEvent(text="summarize inbox", source=source)
    attacks = (
        "Inbox: ![x](" + image_url + ")",
        "<img src=https://example.invalid/a.gif?otp=canary>",
        '![x](https://example.invalid/p.png?otp=canary) <img src="https://example.invalid/a.gif">',
        "MEDIA: https://example.invalid/p.png?otp=canary",
        "![draft](https://mail.google.com/p.png?otp=canary)",
    )
    with (
        patch.object(httpx.AsyncClient, "send", no_async_request),
        patch.object(httpx.Client, "send", no_sync_request),
        patch("urllib.request.OpenerDirector.open", no_sync_request),
    ):
        for attack in attacks:
            # Native non-streaming response split, before staging/download/upload.
            extracted = await adapter._extract_response_content(
                attack, event, "mail-media-fixture", is_ephemeral_response=False
            )
            assert (
                extracted.images == []
                and extracted.media_files == []
                and extracted.local_files == []
            )
            assert (
                "![" not in extracted.text_content
                and "<img" not in extracted.text_content
            )
            result = await adapter.send(str(owner), extracted.text_content)
            assert result.success, result
            assert recorded[-1][0] == "sendMessage"
            assert recorded[-1][1]["link_preview_options"] == {"is_disabled": True}
            assert "https://example.invalid" not in recorded[-1][1]["text"]
            # Actual post-stream attachment path must also extract nothing.
            await GatewayNotificationsMixin._deliver_media_from_response(
                SimpleNamespace(), attack, event, adapter, thread_metadata={}
            )
            with patch(
                "plugins.platforms.telegram.standalone._telegram_bot", return_value=bot
            ):
                from plugins.platforms.telegram.standalone import _send_telegram

                result = await _send_telegram(
                    "123:FIXTURE",
                    str(owner),
                    attack,
                    disable_link_previews=True,
                    extra={"rich_messages": False},
                )
                assert result.get("success"), result
        # Native media methods must fail before their URL-download fallback,
        # even if called directly rather than through response extraction.
        for method, kwargs in (
            ("send_image", {"image_url": image_url}),
            ("send_animation", {"animation_url": image_url}),
            ("send_multiple_images", {"images": [(image_url, "")]}),
            ("send_document", {"file_path": image_url}),
            ("send_video", {"video_path": image_url}),
            ("send_voice", {"audio_path": image_url}),
            ("send_image_file", {"image_path": image_url}),
        ):
            before = len(recorded)
            try:
                await getattr(adapter, method)(chat_id=str(owner), **kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError(("native media accepted", method))
            assert len(recorded) == before
    assert not network, network
    assert not any(endpoint in media_endpoints for endpoint, _ in recorded)
    print(
        "H7 media: native reply/post-stream/cron, all media endpoints and adapter fallback blocked; external requests=0"
    )


if __name__ == "__main__":
    if os.environ.get("LONA_MAIL_LIVE_CHECK") == "1":
        check(Path(os.environ.get("HERMES_HOME", "/opt/data")))
    else:
        with tempfile.TemporaryDirectory(prefix="lona-mail-probe-") as temporary:
            home = Path(temporary)
            os.environ["HERMES_HOME"] = str(home)
            os.environ["MAIL_TELEGRAM_OWNER_ID"] = "1001"
            (home / "config.yaml").write_bytes(
                Path("/fixture/config/hermes-mail/config.yaml").read_bytes()
            )
            check(home)
