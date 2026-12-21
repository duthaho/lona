"""Only provider boundary. No tools, bounded input/output, reserved monthly spend."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .security import BrainError
from .store import now, uid


class BudgetExhausted(BrainError):
    pass


def provider_request(payload, key):
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )

    # No provider redirects: do not forward credentials to another host.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    try:
        with urllib.request.build_opener(NoRedirect).open(
            request, timeout=30
        ) as response:
            raw = response.read(256_001)
            if len(raw) > 256_000:
                raise BrainError("llm_response_too_large")
            return json.loads(raw)
    except Exception:  # noqa: BLE001 -- privacy boundary: contain SDK/body-bearing failures
        raise BrainError("llm_unavailable") from None


def amount(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0:
            raise InvalidOperation()
        return number
    except (InvalidOperation, ValueError):
        raise BrainError("invalid_cost") from None


class LLM:
    def __init__(
        self,
        store,
        models,
        key,
        budget="10",
        tz="Asia/Ho_Chi_Minh",
        prices=None,
        transport=provider_request,
        clock=None,
        models_by_kind=None,
    ):
        self.store, self.models, self.key = store, models, key
        self.budget, self.tz = amount(budget), ZoneInfo(tz)
        self.prices, self.transport = prices or {}, transport
        self.clock = clock or (lambda: datetime.now(self.tz))
        self.models_by_kind = models_by_kind or {}

    def month(self):
        return self.clock().astimezone(self.tz).strftime("%Y-%m")

    def call(self, job, kind, messages):
        last_error = BrainError("unpriced_model")
        for model in self.models_by_kind.get(kind, self.models)[:2]:
            try:
                return self._call(job, kind, messages, model)
            except BudgetExhausted:
                raise
            except BrainError as exc:
                if str(exc) not in {"llm_unavailable", "unpriced_model"}:
                    raise
                last_error = exc
        raise last_error

    def _call(self, job, kind, messages, model):
        if (
            not isinstance(model, str)
            or not re.fullmatch(r"[a-zA-Z0-9_./-]+(?::free)?", model)
            or self.store.clean(model) != model
        ):
            raise BrainError("invalid_model")
        if not self.key:
            raise BrainError("missing_provider_credential")
        encoded = json.dumps(messages, ensure_ascii=False)
        if len(encoded.encode()) > 120_000 or self.store.clean(encoded) != encoded:
            raise BrainError("invalid_llm_input")
        if model.endswith(":free"):
            estimate = Decimal(0)
        elif model in self.prices:
            price = self.prices[model]
            estimate = (
                amount(price["input"]) * len(encoded.encode())
                + amount(price["output"]) * 4096
            ) / 1_000_000
        else:
            raise BrainError("unpriced_model")
        month, call_id = self.month(), uid("llm_")
        with self.store.transaction() as db:
            spent = amount(
                db.execute(
                    "SELECT COALESCE(SUM(cost_usd),0) FROM llm_calls WHERE month=?",
                    (month,),
                ).fetchone()[0]
            )
            if spent + estimate >= self.budget:
                raise BudgetExhausted("budget_exhausted")
            # Reserve before sending. An uncertain failed request keeps its upper-bound charge.
            db.execute(
                """INSERT INTO llm_calls
                (id,job_id,job_kind,provider,model,cost_usd,cost_source,month,created_at)
                VALUES (?,?,?,'openrouter',?,?,'price_table',?,?)""",
                (call_id, job, kind, model, float(estimate), month, now()),
            )
        response = self.transport(
            {
                "model": model,
                "messages": messages,
                "max_tokens": 4096,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "usage": {"include": True},
            },
            self.key,
        )
        usage = response.get("usage", {})
        cost = amount(usage["cost"]) if "cost" in usage else estimate
        with self.store.transaction() as db:
            db.execute(
                "UPDATE llm_calls SET cost_usd=?,cost_source=?,generation_id=? WHERE id=?",
                (
                    float(cost),
                    "provider_reported"
                    if "cost" in usage
                    else "free"
                    if model.endswith(":free")
                    else "price_table",
                    self.store.clean(str(response.get("id", "")))[:100],
                    call_id,
                ),
            )
        try:
            if response["choices"][0].get("message", {}).get("tool_calls"):
                raise ValueError()
            return json.loads(response["choices"][0]["message"]["content"])
        except (KeyError, ValueError, TypeError, IndexError):
            raise BrainError("invalid_llm_json") from None

    def pause(self, job, source_id):
        month = self.month()
        with self.store.transaction() as db:
            db.execute(
                "INSERT OR IGNORE INTO budget_months (month,budget_usd,exhausted_at) VALUES (?,?,?)",
                (month, float(self.budget), now()),
            )
            db.execute(
                "UPDATE jobs SET status='budget_paused',updated_at=? WHERE id=?",
                (now(), job),
            )
            db.execute(
                "UPDATE sources SET status='budget_paused' WHERE id=?", (source_id,)
            )
            notice = db.execute(
                "UPDATE budget_months SET notice_sent_at=? WHERE month=? AND notice_sent_at IS NULL",
                (now(), month),
            )
            if notice.rowcount:
                self.store.delivery(
                    f"budget:{month}",
                    "Brain đã hết budget tháng này. Vẫn lưu capture; sẽ xử lý khi tăng budget hoặc sang tháng mới.",
                )

    def resume(self):
        month = self.month()
        with self.store.transaction() as db:
            previous = db.execute(
                "SELECT budget_usd FROM budget_months WHERE month=?", (month,)
            ).fetchone()
            spent = amount(
                db.execute(
                    "SELECT COALESCE(SUM(cost_usd),0) FROM llm_calls WHERE month=?",
                    (month,),
                ).fetchone()[0]
            )
            if previous is None or (
                self.budget > amount(previous[0]) and spent < self.budget
            ):
                db.execute(
                    "UPDATE jobs SET status='queued' WHERE status='budget_paused'"
                )
                db.execute(
                    "UPDATE sources SET status='fetched' WHERE status='budget_paused'"
                )
                if previous:
                    db.execute(
                        "UPDATE budget_months SET budget_usd=? WHERE month=?",
                        (float(self.budget), month),
                    )
