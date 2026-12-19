"""Thin ingress hook: no tools, vault reads, or LLM calls."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import urllib.request
from pathlib import Path

from .routing import explicit_brain_input
from .security import BrainError, is_owner, owner_id, redact

logger = logging.getLogger("growth_brain")


def compatible():
    try:
        from gateway.run import GatewayRunner
        from hermes_cli.plugins import VALID_HOOKS

        parameters = inspect.signature(
            GatewayRunner._hm_pre_gateway_dispatch_hook
        ).parameters
        return "pre_gateway_dispatch" in VALID_HOOKS and list(parameters) == [
            "self",
            "event",
            "source",
        ]
    except (ImportError, AttributeError, ValueError, TypeError):
        return False


def post(payload, token):
    request = urllib.request.Request(
        "http://brain:8770/v1/inbound",
        data=json.dumps(payload).encode(),
        headers={"X-Brain-Internal-Token": token, "Content-Type": "application/json"},
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(
        request, timeout=8
    ) as response:
        if response.status != 202:
            raise BrainError("ingress_unavailable")
        return json.loads(response.read(32_000))


class Hook:
    def __init__(self, env, send=post, transcriber=None, check=compatible):
        self.owner = owner_id(env)
        self.token = env.get("GROWTH_BRAIN_INTERNAL_TOKEN", "")
        if len(self.token) < 32:
            raise BrainError("missing_internal_token")
        self.send, self.transcriber, self.check = send, transcriber, check
        self.disabled = False

    async def __call__(self, event=None, gateway=None, session_store=None, **kwargs):
        del session_store, kwargs
        if self.disabled:
            return None
        if not self.check() or event is None or not hasattr(event, "source"):
            self.disabled = True
            logger.warning("Growth Brain disabled: incompatible gateway hook")
            return None
        source = event.source
        consumed = False
        reply_only = False
        try:
            payload = {
                "platform": source.platform.value,
                "user_id": source.user_id,
                "chat_id": source.chat_id,
                "chat_type": source.chat_type,
                "thread_id": source.thread_id,
                "edited": bool(getattr(event, "edit_revision", None)),
                "message_id": str(event.message_id),
                "reply_to_message_id": getattr(event, "reply_to_message_id", None),
            }
            if not is_owner(payload, self.owner):
                return None
            text = event.text or ""
            voice = getattr(event.message_type, "value", "") == "voice"
            explicit = explicit_brain_input(text, voice=voice)
            reply_only = not explicit and payload["reply_to_message_id"] is not None
            if not explicit and not reply_only:
                return None
            consumed = True
            removals = {}
            clean = redact(text, redactions=removals)
            payload.update(
                text=clean.strip(),
                redacted=bool(removals),
                kind="voice" if voice else "text",
            )
            if voice:
                paths = getattr(event, "media_urls", [])
                try:
                    if len(paths) != 1:
                        raise BrainError("voice_unavailable")
                    if self.transcriber is None:
                        from tools.transcription_tools import transcribe_audio

                        transcriber = transcribe_audio
                    else:
                        transcriber = self.transcriber
                    transcript = await asyncio.to_thread(
                        transcriber, paths[0], source="gateway"
                    )
                    if (
                        not transcript.get("success")
                        or not isinstance(transcript.get("transcript"), str)
                        or not transcript["transcript"].strip()
                    ):
                        raise BrainError("voice_unavailable")
                    payload["text"] = redact(
                        transcript["transcript"], redactions=removals
                    )
                    payload["redacted"] = bool(removals)
                except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                    payload.update(text="", voice_error=True)
                finally:
                    # Only the consumed voice attachment, not arbitrary user-supplied paths.
                    for name in paths:
                        try:
                            path = Path(name)
                            from hermes_constants import get_hermes_home

                            home = Path(get_hermes_home()).resolve()
                            caches = (home / "cache/audio", home / "audio_cache")
                            if not path.is_symlink() and any(
                                path.resolve().is_relative_to(cache) for cache in caches
                            ):
                                path.unlink(missing_ok=True)
                        except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                            logger.warning("Growth Brain voice cleanup failed")
            try:
                result = await asyncio.to_thread(self.send, payload, self.token)
                if isinstance(result, dict) and result.get("accepted") is False:
                    return None
            except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                # Preserve ordinary Lona replies when lookup is unavailable (D6).
                # A quiz answer can also fall through; the README records this tradeoff.
                if reply_only:
                    return None
                # A failed capture must never fall through into the main agent/session.
                logger.warning("Growth Brain capture unavailable")
                try:
                    adapter = gateway._delivery_adapter_for(source) if gateway else None
                    if adapter:
                        await adapter.send(
                            self.owner, "Brain chưa lưu được capture; hãy gửi lại sau."
                        )
                except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
                    logger.warning("Growth Brain error delivery failed")
            return {"action": "skip", "reason": "growth_brain"}
        except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
            if reply_only:
                return None
            if consumed:
                logger.warning("Growth Brain capture failed before acknowledgement")
                return {"action": "skip", "reason": "growth_brain"}
            self.disabled = True
            logger.warning("Growth Brain disabled: incompatible event signature")
            return None


def register(ctx):
    if os.environ.get("GROWTH_BRAIN_ENABLED", "").lower() != "true":
        return
    if not compatible():
        logger.warning("Growth Brain disabled: incompatible gateway hook")
        return
    try:
        hook = Hook(os.environ)
        # Validate the registration call before mutating the plugin manager.
        inspect.signature(ctx.register_hook).bind("pre_gateway_dispatch", hook)
        ctx.register_hook("pre_gateway_dispatch", hook)
    except (BrainError, TypeError, ValueError):
        logger.warning(
            "Growth Brain disabled: invalid owner, token or hook registration"
        )
