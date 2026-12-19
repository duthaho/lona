# Growth Brain design and ADR: plugin hook + sidecar

Contract: [DUTH-277 spec/plan](../specs/DUTH-277.md), PR #38 at `bc59df6`. duthaho
approved all proposals and risk D7 on 2026-12-19. This document records stage 1;
later behaviors belong to DUTH-279–283.

## ADR — plugin hook + sidecar (accepted)

A thin Hermes plugin registers one `pre_gateway_dispatch` hook and no tools. A
separate brain service owns fetch, storage, deterministic jobs, the LLM client and
owner replies. A pure agent-tool plugin would expose brain reads to shared sessions
and let the main model see secrets before redaction. Cohub adds no useful approval
lifecycle for fixed capture pipelines. A separate bot remains a fallback requiring
a new decision if S0(a/b) fails; implementation never switches automatically.

S0 tested this locally available immutable image digest:
`nousresearch/hermes-agent@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854`.
Identity/reply/media visibility and slash-command skip passed offline. STT is
callable in-process; actual credentials/quality were not tested. Custom Telegram
callbacks bypass the hook, so future confirmations use reply-keyboard text
`✅/❌ <code>`. Stage 2 implements owner-bound, single-use, seven-day nonces.
Compose keeps `latest`: pinning is a separate deployment decision, and no claim is
made about the production digest. Registration and callback checks reject a missing
hook or changed gateway signature, preserving ordinary Lona behavior. Hermes private
chat normalizes to `dm`; its Python 3.14 image provides `hermes_yaml`, used by the
hook when PyYAML is absent.

## Flow and ownership

```mermaid
flowchart LR
  Telegram --> Hook[Owner DM gate, classify, redact]
  Hook -->|ordinary / disabled| Hermes[Lona unchanged]
  Hook -->|brain, skip Hermes| Ingest[Authenticated internal ingest]
  Ingest --> Source[Redacted source and durable queue]
  Source --> Fetch[Checked-IP fetch and redirect validation]
  Fetch --> Redact[Redact fetched text]
  Redact --> LLM[No-tool JSON LLM client and budget ledger]
  LLM --> Validate[Schema, citations, aliases, drift and paths]
  Validate --> Vault[Git wiki and SQLite indexes]
  Vault --> Reply[Fixed owner destination, previews disabled]
```

Both boundaries require Telegram, sender and chat ids equal the allowlisted numeric
owner, `dm`, no topic and no edit. Brain traffic never falls through on STT/sidecar
failure. Missing STT credentials yield an explicit voice error independently of
note/URL capture. The sidecar has no host-published port; Hermes has neither a brain
data mount nor read endpoint. D7 remains: Hermes knows the ingress token and can
forge capture. `/b undo` restores prior page revisions.

## Data contract

Everything lives under `data/brain`: `vault/wiki/`, `vault/sources/YYYY/MM/`,
`brain.db`, `snapshots/`, `redaction.yaml`. Wiki Markdown has JSON-compatible YAML
frontmatter: id, title, aliases, source ids, skills, updated timestamp and recorded
contradictions. Stable slugs/case-folded aliases merge existing concepts. Generated
footnotes link to the real source Markdown. Git commits are pre-scanned; external
hooks/signing are disabled. Updates cannot drop citations, delete over 40% of prior
content or discard recorded contradictions. Explicit undo is the exception and
restores both page text and derived indexes.

The approved DDL is implemented in `apps/brain/brain/migrations/001_up.sql`:
sources; wiki_pages/page_aliases/page_sources/contradictions/wiki_fts;
skills/evidence/level_changes; review_items/review_log/practice_sessions;
jobs/llm_calls/budget_months/outbound_messages/settings. Later-stage tables are empty.
Two operational tables extend it: `inbound_receipts` deduplicates Telegram message
ids; `deliveries` claims replies before sending. `PRAGMA user_version` versions the
schema. `001_down.sql` reverses the initial schema only, tested on disposable DBs
and never run by the service. SQLite uses WAL, foreign keys, secure delete and one
serialized writer. Additive migration 002 records `sources.origin='hook'`, canonical
redacted capture fingerprints on receipts, and durable ingress-rate events. It
upgrades populated v1 stores without rewriting migration 001 and has a tested down
path to v1. Legacy receipts without fingerprints reject replay with 409; operators
can resend using a new Telegram message id. Git/files and SQLite have separate transactions; after a crash
at that boundary, rebuild indexes from the committed vault before retrying work.

## Threat model and cost

- **T1:** no-tool requests, untrusted-data prompt boundary, strict field/type/size
  validation, prose citations, source-only URLs, HTML/image rejection, fixed paths,
  git revisions and Telegram previews disabled. The model never executes actions.
- **T2:** one configurable `redact()` handles NFKC, encoded URL credentials, required
  token patterns and exact environment secrets. It gates capture, fetch, provider
  input/output and pre-commit writes. Errors/logs are body-free; private archives
  and a rotation/history-purge runbook cover operations. Unknown secrets can evade
  pattern-based detection.
- **T3:** matching owner/sender/private-chat ids at both boundaries, groups/topics/
  edits denied, fixed owner outbound target, no Hermes brain tools.
  D7 also enforces a persistent global quota of 20 requests per rolling minute and
  300 per rolling day, configured by `GROWTH_BRAIN_INBOUND_PER_MINUTE` and
  `GROWTH_BRAIN_INBOUND_PER_DAY`. All valid owner requests count, including replays;
  exhaustion returns 429 before capture/job writes. Source origin is assigned by
  the server and identifies the ingest route, not whether a human authored input.
- **T4:** http(s), no userinfo/unusual ports, public DNS addresses only, connection
  pinned to the validated IP with TLS hostname verification, recheck every redirect
  (maximum five), no cookies/credentials, type/size/socket limits and wall-time watchdog.
  NAT64 prefixes `64:ff9b::/96` and `64:ff9b:1::/48` are explicitly blocked.
- **T5/T6:** MCP/GitHub are later stages; no read listener, MCP token command or
  GitHub credential is introduced here.

Every provider call uses `brain.llm.LLM.call`, with OpenRouter defaults/fallback
from Hermes config and an optional distill model override. Unknown pricing refuses
calls (D4); free models reserve zero. A verified local price table supplies paid
input/output prices. The ledger reserves an upper bound before sending, reconciles
reported cost, retains unknown failed-call charges and separately accounts for
fallback attempts. Exhaustion pauses jobs while capture continues and queues one
notice per local month. Month rollover or budget increase resumes work. Hermes STT
costs remain outside the brain LLM ledger.

Telegram has no send idempotency key. An uncertain `sending` delivery is not retried
automatically, avoiding duplicate monthly notices; notifications can require manual
reconciliation even though captures remain durable.

## Operations and verification

Opt-in deploy generates the internal token, enables the plugin before gateway startup, seeds
shared redaction config and starts the brain profile. Disabling the flag disables
the plugin/stops the sidecar, retaining data. Nightly consistent DB snapshots and
explicit backups include the separate vault; tar archives are mode `600`. The
transactional updater also backs up/restores brain state. Fresh-host restore and
index rebuilding are tested. The [module README](../../apps/brain/README.md)
documents the API, secrets by name, recovery limitations and operational commands.

`apps/brain/tests/test_brain.py` and `tests/brain_integration_test.sh` cover AC1–5,
AC17–21: capture/error/replay, alias merge and contradictions, owner matrix, secret
canaries across storage/history/provider boundaries, schema/path/drift rejection,
SSRF/redirect limits, budget/rollover, migration up/down, snapshots/restore, disabled
deploy and hook signature fallback. `tests/hermes_probe.py` verifies the real Hermes
gateway boundary on the S0 digest without network. Six distill categories form the
offline/human matrix: Vietnamese facts, noisy HTML, existing concept, contradiction,
injected web/voice secret, unreachable source. Offline assertions do not certify a
live model; human rubric review precedes enabling/changing that model. Verification
performs no production deployment or shared-database migrations.
