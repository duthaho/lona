# Isolated Gmail/Calendar assistant

Implements the approved [DUTH-303 contract](https://github.com/duthaho/lona/pull/54)
(`docs/specs/DUTH-303.md`, spec head `a59af65`). Off by default: leave
`MAIL_ENABLED=false` until security review, H7 and live Q8 have passed.
The ordinary Hermes bot never receives email/calendar content.

## Boundary and API

Two extra services run under Compose profile `mail`:

- `mailbroker`: Python standard library only; owns the Google refresh token.
  UID `MAILBROKER_UID` (default 10701) must differ from `HERMES_UID` and root.
  Read-only root filesystem, tmpfs, no capabilities, no published port.
- `hermes-mail`: a separate Codex-only gateway, its own Telegram bot and home.
  No root `.env`, dashboard, Runs API, profiles, skills, memory, web, terminal,
  interpreters or delegation. Its process uses a minimal derived image from
  pinned Hermes v1.1.0. It bypasses s6 (no extra services), with Compose `init`.

Only these two containers join `mail_internal` (`internal: true`). The broker
has its own Google egress bridge; the mail gateway has its own Telegram/model
egress bridge. Main Hermes, Cohub and Brain share neither network nor mount.
Egress hosts/methods/paths/query names/headers are allowlisted in the broker's
single HTTPS wrapper; redirects and environment proxies are disabled.

`POST http://mailbroker:8772/mcp` is stateless MCP Streamable HTTP (JSON response
mode), authenticated with a bearer client token whose SHA-256 hash is stored by
the broker. Only six tools are listed or dispatched:

| Tool | Arguments | Google operation |
| --- | --- | --- |
| `mail_search` | `q`, optional `max_results` (1–25) | List mail and read metadata |
| `mail_get_message` | `message_id` | Read one message |
| `mail_get_thread` | `thread_id` | Read at most 20 messages / 60,000 encoded characters |
| `mail_create_draft` | See below | Create a Gmail draft |
| `cal_list_events` | RFC3339 `time_min`, `time_max` (window ≤31 days) | Read primary calendar |
| `cal_get_event` | `event_id` | Read one primary-calendar event |

Unknown tools/methods fail before Google I/O. Batches are rejected; HTTP bodies
above 1 MiB return 413. Tool errors contain fixed codes, never Google response
bodies or credentials. `GET /health` returns only health and scope names and
fails closed without working authorization. It is not published to the host.

Exactly these OAuth scopes are checked at startup and every refresh:

- `https://www.googleapis.com/auth/gmail.readonly`
- `https://www.googleapis.com/auth/gmail.compose`
- `https://www.googleapis.com/auth/calendar.events.readonly`

**`gmail.compose` itself permits sending.** No Google scope offers drafts
without send. Calendar writes are prevented by scope; Gmail writes other than
creating drafts are prevented by token isolation and the six-operation broker.
Defense-in-depth deny rules in the main gateway match only `mcp_*` tool names;
built-in tools such as `patch` retain their pre-integration approval behavior.
Docker/root users on the host, including the Multica runtime, remain trusted
and can read the token (R6 option c, explicitly accepted by duthaho). Doctor
lists Docker group members, including primary-group members, by name only.

## Drafts and untrusted content

`mail_create_draft` requires `request_id` (canonical UUID) and `body_text`
(nonempty, ≤20,000 characters), and either:

- `reply_to_message_id`: no `to`, `cc` or `subject` is accepted. Broker fetches
  the original, chooses its single `From` mailbox, never `Reply-To`, preserves
  `threadId`, `In-Reply-To` and `References`, and adds `Re:` once. A differing
  `Reply-To` is returned as `reply_to_ignored` with a warning for the owner.
- `to` (array of mailbox strings), optional `cc` (array), `subject`: at most
  ten recipients total; no CR/LF in headers, Bcc, attachments or custom headers.

Only a single text/plain MIME part is created, with `X-Lona-Request-Id`.
SQLite stores a reservation before the POST and the result afterwards. Concurrent
and repeated calls share that result for 24 hours. An ambiguous failure/crash
returns `draft_outcome_unknown_inspect_gmail`; the owner must inspect Drafts
rather than retry with a new UUID. Limits persist across restarts: 5 drafts per
10 minutes and 30 per day. Audit entries contain operation, result, identifiers
and recipient domains, never message bodies, search text or tokens.

Mail/calendar fields are tagged `untrusted: true`, escaped and wrapped with
the source message/event `id`. Reply References chains are preserved up to
60,000 characters and folded by the MIME encoder; CR/LF remains rejected. The
broker drops HTML scripts/styles/comments/hidden elements, attachment data,
bidi/zero-width/tag controls, and bounds bodies and threads. The mail SOUL
requires flagging embedded assistant instructions and drafting only at the
owner's explicit request. These are behavioral controls: live injection tests
are still mandatory; sanitization cannot prove model behavior.

Telegram resolves exactly six MCP tools plus `clarify` and `session_search`.
Cron gets the five read tools only. The derived image adds two fixed toolsets
so cron cannot inherit draft creation through generic MCP discovery.
All outgoing reply, clarify and standalone cron payloads have previews disabled
and external URLs defanged. Rich-message delivery is disabled, entities/URL
buttons are stripped and only the owner's positive DM chat id can be a target.
The Bot API transport accepts only a finite list of text/polling/control
endpoints; every payload with a chat id must target the owner. All media and
unknown endpoints are denied, including captionless payloads, albums and thumbnails.
Hash-gated extraction patches remove Markdown/HTML images before the gateway
splits attachments. Native adapter media methods also reject calls before URL
upload/download fallbacks; streaming and cron retain the same text-only boundary.
Bare domains with any alphabetic/IDN TLD are defanged, with only the two exact
Google hosts exempted. The broker's Python base is pinned to a multi-platform
OCI digest.

The minimal PTB/toolset/extraction/adapter patches are guarded by hashes of the pinned upstream
files: changes fail the build pending review and H1–H7 reruns.

## Human setup (duthaho, after code review)

Never paste credentials into source, root `.env`, PR/issue comments or chat.
Run the following privately over SSH. Broker secrets use 700 directories / 600
files and the broker UID; the mail home and its secrets use the Hermes UID.

1. Create the dedicated Google account, enable 2-Step Verification and store
   its password in your password manager. Do not use it for high-value logins:
   its mail, including OTPs, can pass through OpenAI via the Codex subscription.
2. Create a separate Telegram bot in BotFather. Do not reuse the main bot.
3. As the agent Google account, create a Google Cloud project and enable Gmail
   API and Google Calendar API. Set up an External consent screen with exactly
   the three scopes above, and the account as test user. Follow D7's publishing
   instructions; Testing-mode refresh tokens expire after seven days. The
   single-user unverified-app consent warning is expected.
4. Create a Desktop OAuth client. Copy its downloaded client JSON directly to
   the server over SSH. Run `./deploy.sh hermes mail-auth --client-file <path>`.
   Open the printed consent URL as the **agent account**. Paste the entire
   loopback redirect URL at the hidden terminal prompt; the local page failing
   to load is expected. PKCE S256 and the state value are checked before exchange.
   Confirm `authorized as …, scopes OK`; delete the downloaded client file.
5. Capture the consent screen showing exactly those scopes for security review
   (no credential values), and attach the screenshot to the implementation PR.
6. Run `./deploy.sh hermes mail-setup`, privately enter the new bot token and
   your one positive Telegram user id, then run `./deploy.sh hermes mail-token`.
   Root `.env` gets only `MAIL_TELEGRAM_OWNER_ID`, never the mail bot token.
7. Run `./deploy.sh hermes mail-cli auth login` for the mail instance's own
   Codex device login. No OpenRouter fallback receives mail. On quota failure,
   the assistant must report unavailable rather than switch providers.
8. Hoàng-Security and Diễm-QA run the contract's live Q1–Q9 with synthetic mail
   only, including Q8 and [F-INJ-4b](fixtures/hermes-mail/F-INJ-4b.md) in chat and cron against a QA-controlled URL. Start just the broker with
   `docker compose -f docker-compose.yml -f docker-compose.hermes.yml --profile mail up -d mailbroker`,
   then use a supervised test run (`mail-cli gateway run`) before leaving the mail profile
   enabled. Keep the main gateway out of these tests. Record folder/event counts,
   Telegram transcripts, audit excerpts and screenshots, without tokens.
9. Only after H7 + Q8 and security acceptance, set `MAIL_ENABLED=true`, run
   `./deploy.sh hermes up` and `./deploy.sh hermes doctor`. `/start` the mail bot.
   Every `up` reconciles the independent inbox/calendar briefing job at
   `CHIEF_BRIEFING_TIME` (default 08:00), `CHIEF_TIMEZONE` (Asia/Ho_Chi_Minh).
   No mail content is added to the main bot's briefing or sessions.

If operator-edited mail config drifts, deploy fails closed. `mail-sync` restores
the reviewed mail config and SOUL; mail profiles/skills/plugins must remain
empty. Do not add a second user, group or extra environment key to its `.env`.

## Revoke, update and backup

`./deploy.sh hermes mail-revoke` revokes Google's grant, removes the saved Google
credentials and client hash, stops both mail services and rotates the client
token. Normal `mail-token` rotation hot-reloads the broker digest and
restarts an already-running mail gateway to refresh its cached MCP header; no
manual operator restart is needed. Also revoke the bot token with BotFather `/revoke`. If remote revocation
fails, the command fails, removes the local Google grant and client hash in `finally`, and stops
the services; manually remove the app in
Google Account → Security → Third-party access, or delete the Cloud OAuth client.
Set `MAIL_ENABLED=false`, then `./deploy.sh hermes up` to keep mail stopped.

`hermes update` builds the mail image from the selected `HERMES_IMAGE`, checks
upstream hashes and runs the exact-tool-set gate before starting a candidate.
Capability drift rejects the candidate and restores both gateway images;
post-start health checks also remain in place. Both gateways share the pinned base
but have independent homes. Rollback preserves the live mail `.env`, `secrets/`
and Codex `auth.json` (including logout); broker secrets and state are untouched.
The new broker SQLite table initializes idempotently; no existing application
schema is migrated. Rollback stops this service and retains its state, rather
than deleting the idempotency/rate-limit history.

`hermes backup` and pre-update snapshots include the mail home except `.env`
and `secrets/`. Broker-owned `state.db` and `audit.log` are exported through
`dc exec mailbroker`, never host `tar` over the unreadable broker tree. Export
failure aborts backup. Broker `secrets/` is never included. Archives are 600 in
`backups/` (700). Sessions **contain private mail content** and the mail instance's
Codex login is backed up like main Hermes. Protect those archives accordingly.
On a new host, re-run mail-auth, mail-setup, mail-token and the human QA gate.
Manual restores must provision broker state using the broker UID; host tar
extraction alone does not set its ownership.

## Verification and review guide

Run from the repository root, using the repository's existing Python/PyYAML and
Brain test dependencies for the full suite. No new runtime dependency is added.

```sh
bash tests/mailbroker_test.sh
MAIL_RUNTIME_TEST=1 bash tests/hermes_mail_runtime_test.sh
MAIL_RUNTIME_TEST=1 bash tests/hermes_mail_update_test.sh
docker build -t lona-mailbroker:duth303 apps/mailbroker
MAIL_CONTAINER_TEST=1 python3 -m unittest discover -s tests -p mailbroker_container_test.py -v
bash tests/run.sh
ruff check apps/mailbroker config/hermes-mail scripts/hermes_mail.py tests/*mail*.py
bash -n deploy.sh scripts/*.sh tests/*.sh
```

- B1–B14: `apps/mailbroker/tests/test_broker.py` uses a fake Google transport
  and actual local HTTP requests. OAuth `invalid_grant` and failed revocation
  exercise the real urllib transport against a loopback HTTP server; no fake
  error dictionaries bypass HTTP error handling. No Google account is used.
- C1–C3/C5: static Compose membership/mount assertions plus disposable Docker
  DNS/TCP, non-root, filesystem and snapshot-export probes; all test stacks stop
  in `finally`. Inert caller commands preserve the real topology without
  starting Telegram bots. No shared Docker services are changed.
- C4/C6: secret-excluding backup merge, preservation on rollback and a fake
  candidate with an extra `terminal` tool failing the actual image's H1 check
  inside the transactional updater, restoring both image references.
- H1–H7: actual v1.1.0 MCP discovery, tool resolution and approvals handler;
  actual Telegram reply/clarify/standalone-cron methods with a fake Bot API
  transport. H6 compares all 62 pinned built-ins across the twelve main/baseline/
  profile configs with immutable pre-implementation main `1f75490`; its git
  objects must be available (fetch history when using a shallow clone). The update
  gate runs offline before candidate startup and after startup for health.
- Q1–Q9 and the OAuth-consent screenshot require the human account. Offline
  tests do not replace them. Keep mail disabled until they pass.

Review commits in order: broker → gateway/Compose → lifecycle/doctor → docs.
Review `google.py` and the negative transport tests first, then credential mounts,
Telegram guard, backup/rollback and the host-trust doctor output. Mandatory
security review remains in force; no review skip is requested.

### Accepted Low follow-up (L-2)

The broker cannot establish whether a new draft was requested in the owner's
current turn: its MCP request contains only model-supplied arguments, not a
trusted owner-turn attestation. The SOUL requires explicit owner intent and
reporting the actual recipient; the owner reviews every draft in Gmail before
sending (accepted draft-persuasion risk R1). Deterministic detection plus an
unrequested-draft warning needs trusted turn provenance or a separate owner
confirmation UI. Do not treat a model-provided boolean as authorization. This
remains a follow-up, not a claimed part of the H-1 fix.
