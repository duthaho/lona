# DUTH-277: Growth Brain, a second brain module for skill and career growth

## Context and problem

duthaho wants a "second brain" that helps him grow his skills and career. His stated target is Staff/Principal Engineer and AI Agents specialist. He has no existing notes to migrate. He wants to use it by chatting with lona over Telegram. He accepts sending his data to cloud LLM providers. He wants it built as a module of lona, not as a separate product.

Most second-brain systems fail because of the collector's fallacy: saving material feels like learning it, so the vault grows while skills don't. The owner also spends time organising notes instead of practising and shipping work. This module has to avoid that. It measures progress by demonstrated skill and produced work, not by note count. The LLM does the filing, so the owner never has to organise anything by hand.

Raw activity already exists and can serve as evidence of skill: PRs in duthaho's GitHub repos, posts on duthaho.dev, the weekly tech newsletter and the Studio Team videos. Today none of it is linked to a skill model or a goal.

## Goals

- G1: **Capture with no friction.** Any link, note, voice note or file sent to the lona bot is stored and processed without the owner choosing a folder or tag.
- G2: **LLM-maintained wiki.** Captured sources are distilled into a Markdown wiki of concept pages. The LLM creates, updates and cross-links the pages and flags contradictions. The owner never files anything.
- G3: **Skill Map with evidence.** A skill tree aligned with the Staff/Principal + AI Agents target. Each skill has a self-declared level and a list of evidence items (PR, post, video, design decision, captured learning), each linking to a source.
- G4: **Practice.** Daily recall questions on Telegram, scheduled by spaced repetition and drawn from the wiki. Answers are graded, and the next review date adapts to the grade. Weak skills get targeted exercises.
- G5: **Reflect.** A weekly and a monthly review on Telegram. It covers what was learned, practised and produced, which skills moved, the gaps against the target and the suggested focus for the next period.
- G6: **Context for other agents.** Other agents can query the brain read-only (for example "what do I know about X", "my past decisions on Y"), so Claude Code and Multica agents can use the owner's context.
- G7: **Owned and portable.** The source of truth is plain Markdown plus a small structured store in lona's `data/`. Everything is covered by `deploy.sh … backup` and can be opened in Obsidian.

## Non-goals

- Importing notes from Notion, Obsidian or other tools. The owner has none.
- Multi-user support or sharing. This is single-owner, like lona itself.
- Local or offline models. Cloud LLMs through lona's existing provider configuration are accepted.
- A rich web UI in the first release. Telegram is the primary interface. A read-only view in the existing dashboard (Cohub) is optional and comes later.
- Supporting the OpenClaw runtime in the first release (see Constraints).
- Automatic career actions such as applying to jobs or writing a CV. The Skill Map evidence makes these possible later, but they are out of scope.
- Calendar or email ingestion.

## Users and use cases

Single user: **duthaho (owner)**, a senior engineer who already uses lona on Telegram and runs the Multica Build and Studio teams.

- **UC1 Capture:** He reads an article on agent memory and forwards the link to the bot. Later he sends "learned: pgvector HNSW needs ef_search tuning for recall".
- **UC2 Ask:** "What do I know about RAG evaluation?" He gets an answer grounded in his own wiki pages, with citations to the sources he captured.
- **UC3 Practice:** Every morning the bot asks 3–5 recall questions. He answers in free text, the bot grades each answer and reschedules it.
- **UC4 Evidence:** After a PR on talentflow merges, it shows up as evidence under "Security: data protection" without any manual step.
- **UC5 Reflect:** On Sunday evening he gets a weekly review: four sources learned, two PRs and one video produced, "Distributed systems" has had no activity for three weeks, so next week's suggestion is a design exercise.
- **UC6 Agent context:** While working in Claude Code, an agent asks the brain for his past architecture decisions on multi-tenancy before proposing a design.

## Acceptance criteria

Capture and wiki
- AC1: Given the bot is running, when the owner sends a URL with no command, then within 2 minutes the source is stored (original URL, fetched text, capture time) and the bot replies with a 1–3 line summary and the wiki pages it created or updated.
- AC2: Given the owner sends a free-text note prefixed `learned:` or `note:`, or a voice note, then it is stored as a source (voice notes are transcribed) and distilled into the wiki in the same way as AC1.
- AC3: Given a new source covers a concept that already has a wiki page, when it is distilled, then the existing page is updated in place (no duplicate page) and the page lists every source it draws on.
- AC4: Given a new source contradicts a statement on an existing page, then the page records the contradiction with both sources, and the bot's reply mentions it.
- AC5: Given a URL that cannot be fetched (paywall, 4xx/5xx, timeout), then the bot says so plainly, keeps the URL as an unprocessed source, and does not invent content.

Ask
- AC6: Given the owner asks a question in chat, then the answer uses only his wiki and sources, cites the pages or sources used, and says "not in your brain yet" instead of guessing when nothing relevant exists.

Skill Map
- AC7: Given first use, when the owner runs the onboarding command, then a starter Skill Map for Staff/Principal Engineer + AI Agents is proposed. He can accept, edit, add or remove skills by chat, and the result is saved.
- AC8: Given the Skill Map exists, when the owner asks for it, then he sees each skill with its level (1–5), evidence count, last activity date, and the top gaps.
- AC9: Given a configured GitHub account and repo list, when a PR authored by the owner is merged, then within 24 hours it is proposed as evidence for one or more skills, and it is recorded after one-tap confirmation in Telegram.
- AC10: Given a new captured source, a duthaho.dev post or a delivered video, then it is linked as evidence to the matching skills, and the owner can move or remove any evidence link by chat.

Practice
- AC11: Given wiki pages exist, at the owner's configured daily time, then the bot sends 3–5 recall questions generated from due pages. Due dates follow a spaced-repetition schedule.
- AC12: Given the owner answers a question, then the bot grades it (again / hard / good / easy, with a one-line explanation and the reference answer) and reschedules the item. An item answered "again" is asked again within 24 hours.
- AC13: Given the owner skips a session, then no more than one reminder is sent that day, and due items carry over without piling up beyond the daily cap.

Reflect
- AC14: Given a week of activity, every Sunday at the configured time, then the bot sends a weekly review covering sources captured, items practised and recall rate, evidence added per skill, skills with no activity for 21+ days, and 1–3 concrete focus suggestions tied to the target.
- AC15: Given a month of activity, on the first day of the month, then a monthly review shows level-change suggestions per skill, each justified by evidence. Levels change only after the owner confirms.

Agent context
- AC16: Given an MCP-capable client configured with the brain's endpoint and a token, then it can search the wiki, read a page and list skills/evidence. It cannot write, and requests without a valid token are rejected.

Ownership and operations
- AC17: Given the module is enabled, then all brain data lives under lona's `data/` directory as Markdown pages plus a single structured store, and `./deploy.sh hermes backup` includes it. A restore on a fresh host brings back the wiki, Skill Map, evidence and the review schedule.
- AC18: Given the module is disabled in `.env`, then lona behaves exactly as before and no brain jobs run.
- AC19: Given Telegram traffic from any user not in `TELEGRAM_ALLOWED_USERS`, then the brain neither stores nor answers it.

## Constraints

- **Runtime:** Hermes first. Hermes already provides Telegram, memory, skills, cron jobs, plugins and the Cohub control plane, which this module builds on. OpenClaw support is deferred.
- **Integration shape:** It ships inside the lona repo, is deployed by `deploy.sh`, and is configured only through `.env` and `config/`. It follows the existing Hermes skill/plugin and Compose overlay patterns. Đông-SA decides at the `plan` step whether it is a Hermes plugin, a sidecar service, a Cohub workflow set, or a combination.
- **Models:** Uses lona's existing provider configuration (OpenRouter or a subscription provider). No new provider secrets. The default must work on the configured model chain. Model choice per job (distill, grade, review) must be configurable.
- **Cost:** It must have a configurable monthly LLM budget. When the budget is reached, it degrades to capture-only and tells the owner. The monthly target is a product decision for duthaho; the default proposal is USD 10/month.
- **Privacy:** Cloud LLMs are accepted, but secrets must never be stored. Tokens or keys pasted into chat are redacted before storage and before being sent to an LLM. The MCP endpoint binds to loopback by default, like the other lona dashboards.
- **Language:** Wiki pages are written in the language of the source. Chat replies follow the owner's language (Vietnamese by default).
- **Storage:** Markdown is the source of truth for wiki pages. The structured store is limited to what Markdown handles poorly (review schedule, evidence links, budget). No new database server unless Đông-SA justifies it.

## Risks

- **Wiki drift or hallucinated merges.** The LLM can corrupt good pages while updating them. Mitigation: every page edit is versioned (git inside the vault), every claim cites its source, and pages can be rolled back.
- **Free-model quality.** OpenRouter free models may grade or distill poorly. Mitigation: per-job model configuration, and a small evaluation set in tests.
- **Notification fatigue.** Too many quizzes and reviews will get muted. Mitigation: daily caps, one reminder at most, and configurable schedule plus pause.
- **Self-assessed levels are vanity metrics.** Mitigation: a level changes only with evidence plus owner confirmation, and evidence links to real artifacts.
- **GitHub token scope.** Reading PRs needs a token. Mitigation: reuse the existing optional `GITHUB_TOKEN`, read-only, limited to listed repos.
- **Prompt injection from captured web pages.** A captured page could instruct the agent. Mitigation: fetched content is treated as data. Distillation runs without tools that have side effects. Hoàng-Security does a threat model at `plan`.
- **Scope creep.** This is a multi-stage product. Mitigation: staged delivery, with each stage usable on its own.

## Open questions

None open for spec review. These decisions are defaulted, and the requester can override them at plan approval:
- Hermes-only first release (Constraints). Owner: duthaho.
- Default LLM budget of USD 10/month. Owner: duthaho.
- Repos counted as evidence default to all public repos of `duthaho` on GitHub. Owner: duthaho.

## Rollout and rollback

- Behind a single `.env` flag (for example `GROWTH_BRAIN_ENABLED`, default off). Existing deployments are unaffected until it is enabled.
- Delivered in stages. Each stage is usable on its own: capture+wiki+ask → Skill Map + evidence → practice → reflect → MCP access.
- Rollback: set the flag off and redeploy. Data under `data/` is left untouched so it can be re-enabled later. The backup taken before each update follows lona's existing update flow.

## Plan

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
