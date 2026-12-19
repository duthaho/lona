"""Optional offline integration probe; execute in the S0 Hermes image."""

import asyncio
import os
from unittest.mock import Mock, patch

from brain.hermes_plugin import Hook, compatible, register
from gateway.config import Platform
from gateway.platforms.event import MessageEvent, MessageType
from gateway.run import GatewayRunner
from gateway.session import SessionSource

assert compatible()
os.environ.update(
    GROWTH_BRAIN_ENABLED="true",
    GROWTH_BRAIN_OWNER_ID="1001",
    TELEGRAM_ALLOWED_USERS="1001",
    GROWTH_BRAIN_INTERNAL_TOKEN="fixture-" + "a" * 40,
)
registered = []


class Context:
    def register_hook(self, name, callback):
        registered.append((name, callback))

    def register_tool(self, *args, **kwargs):
        raise AssertionError("tool exposed")


register(Context())
assert len(registered) == 1 and registered[0][0] == "pre_gateway_dispatch"
received = []
hook = Hook(os.environ, send=lambda data, token: received.append(data))
runner = object.__new__(GatewayRunner)
runner._scale_to_zero_note_real_inbound = Mock()
runner._is_user_authorized_for_source = Mock(side_effect=AssertionError("fell through"))


async def invoke(name, **kwargs):
    return [await hook(**kwargs)]


source = SessionSource(
    platform=Platform.TELEGRAM, chat_id="1001", user_id="1001", chat_type="dm"
)


async def check():
    with patch("hermes_cli.lifecycle.ainvoke_hook", side_effect=invoke):
        for i, text in enumerate(["note: sk-fixturecredential123", "/b status"], 1):
            event = MessageEvent(
                text=text,
                source=source,
                message_id=str(i),
                message_type=MessageType.TEXT,
            )
            assert await runner._handle_message(event) is None


asyncio.run(check())
assert len(received) == 2 and "sk-fixture" not in received[0]["text"]
with patch.object(
    GatewayRunner, "_hm_pre_gateway_dispatch_hook", lambda self, event: None
):
    assert not compatible()
    register(Context())
    assert len(registered) == 1
print(
    "Pinned Hermes registration, YAML redaction, gateway skip and signature fallback: PASS"
)
