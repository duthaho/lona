"""Validate untrusted JSON before deterministic, cited wiki updates."""

from __future__ import annotations

import json
import re

import yaml

from .security import BrainError, safe_slug
from .store import now, uid

URL = re.compile(r"https?://[^\s<>\])]+", re.IGNORECASE)
CITE = re.compile(r"\[\^([^\]\s]+)\]")


def validate(result, store, source_id):
    if (
        not isinstance(result, dict)
        or set(result) != {"summary", "pages"}
        or not isinstance(result["summary"], str)
        or not 1 <= len(result["summary"]) <= 500
        or len(result["summary"].splitlines()) > 3
        or not isinstance(result["pages"], list)
        or not 1 <= len(result["pages"]) <= 5
    ):
        raise BrainError("invalid_distill_schema")
    serialized = json.dumps(result, ensure_ascii=False)
    if store.clean(serialized) != serialized or re.search(
        r"<[^>]+>|!\[|javascript:|data:|file:", serialized, re.IGNORECASE
    ):
        raise BrainError("unsafe_distill_output")
    known = {
        row["id"]: row["url"] for row in store.db.execute("SELECT id,url FROM sources")
    }
    prepared, identities, all_aliases = [], set(), set()
    for page in result["pages"]:
        if (
            not isinstance(page, dict)
            or set(page)
            != {"slug", "title", "aliases", "sources", "markdown", "contradictions"}
            or not isinstance(page["title"], str)
            or not 1 <= len(page["title"]) <= 150
            or not isinstance(page["markdown"], str)
            or not 1 <= len(page["markdown"]) <= 24_000
            or not isinstance(page["aliases"], list)
            or len(page["aliases"]) > 20
            or any(
                not isinstance(alias, str) or not 1 <= len(alias) <= 100
                for alias in page["aliases"]
            )
            or not isinstance(page["sources"], list)
            or not all(isinstance(s, str) for s in page["sources"])
            or not isinstance(page["contradictions"], list)
            or len(page["contradictions"]) > 20
        ):
            raise BrainError("invalid_page_schema")
        slug = safe_slug(page["slug"])
        citations = set(page["sources"])
        if source_id not in citations or not citations <= known.keys():
            raise BrainError("invented_citation")
        if not set(CITE.findall(page["markdown"])) <= citations:
            raise BrainError("invented_citation")
        allowed_urls = {url for key, url in known.items() if key in citations and url}
        if not set(URL.findall(page["markdown"])) <= allowed_urls:
            raise BrainError("invented_url")
        # Every prose paragraph must cite a real source. Headings contain no factual prose.
        for paragraph in re.split(r"\n\s*\n", page["markdown"].strip()):
            if paragraph.startswith("#") and "\n" not in paragraph:
                continue
            refs = set(CITE.findall(paragraph))
            if not refs or not refs <= citations:
                raise BrainError("uncited_claim")
        matches = set()
        for alias in {
            slug,
            page["title"].casefold(),
            *[a.casefold() for a in page["aliases"]],
        }:
            row = store.db.execute(
                """SELECT id FROM wiki_pages WHERE slug=? OR lower(title)=?
                UNION SELECT page_id FROM page_aliases WHERE alias=?""",
                (alias, alias, alias),
            ).fetchall()
            matches.update(r[0] for r in row)
        if len(matches) > 1:
            raise BrainError("ambiguous_page_merge")
        existing = (
            store.db.execute(
                "SELECT * FROM wiki_pages WHERE id=?", (next(iter(matches)),)
            ).fetchone()
            if matches
            else None
        )
        identity = existing["id"] if existing else slug
        if identity in identities:
            raise BrainError("duplicate_concept")
        identities.add(identity)
        proposed_aliases = {
            slug,
            page["title"].casefold(),
            *[a.casefold() for a in page["aliases"]],
        }
        if all_aliases & proposed_aliases:
            raise BrainError("duplicate_concept")
        all_aliases.update(proposed_aliases)
        if existing:
            slug = existing["slug"]
            old_text = store.path(existing["path"]).read_text()
            old = old_text.split("\n---\n", 1)[1]
            old_metadata = yaml.safe_load(old_text.split("---", 2)[1])
            if not all(
                item in page["contradictions"]
                for item in old_metadata.get("contradictions", [])
            ):
                raise BrainError("dropped_contradiction")
            old_sources = {
                r[0]
                for r in store.db.execute(
                    "SELECT source_id FROM page_sources WHERE page_id=?",
                    (existing["id"],),
                )
            }
            if (
                not old_sources <= citations
                or len(page["markdown"]) < len(old.split("\n## Sources\n")[0]) * 0.6
            ):
                raise BrainError("wiki_drift")
        for contradiction in page["contradictions"]:
            if (
                not isinstance(contradiction, dict)
                or set(contradiction) != {"source_a", "source_b", "statement"}
                or not isinstance(contradiction["source_a"], str)
                or not isinstance(contradiction["source_b"], str)
                or contradiction["source_a"] == contradiction["source_b"]
                or contradiction["source_a"] not in citations
                or contradiction["source_b"] not in citations
                or not isinstance(contradiction["statement"], str)
                or not 1 <= len(contradiction["statement"]) <= 1000
                or URL.search(contradiction["statement"])
            ):
                raise BrainError("invalid_contradiction")
        prepared.append((slug, existing, page))
    if URL.search(result["summary"]):
        raise BrainError("summary_url_forbidden")
    return prepared


def apply(result, store, source_id):
    with store.transaction():
        prepared = validate(result, store, source_id)
        names, contradicts = [], False
        for slug, existing, page in prepared:
            page_id = existing["id"] if existing else uid("pg_")
            metadata = {
                "id": page_id,
                "title": page["title"],
                "aliases": sorted({slug, page["title"], *page["aliases"]}),
                "sources": sorted(set(page["sources"])),
                "skills": [],
                "updated": now(),
                "contradictions": page["contradictions"],
            }
            if existing:
                old_metadata = yaml.safe_load(
                    store.path(existing["path"]).read_text().split("---", 2)[1]
                )
                metadata["skills"] = old_metadata.get("skills", [])
                metadata["aliases"] = sorted(
                    set(metadata["aliases"] + old_metadata.get("aliases", []))
                )
            body = page["markdown"].strip()
            if page["contradictions"]:
                contradicts = True
                body += "\n\n## Contradictions\n" + "\n".join(
                    f"- {item['statement']} [^{item['source_a']}] [^{item['source_b']}]"
                    for item in page["contradictions"]
                )
            body += (
                "\n\n## Sources\n"
                + "\n".join(
                    f"[^{key}]: ../{store.source(key)['content_path']}"
                    for key in metadata["sources"]
                )
                + "\n"
            )
            store.write(
                f"wiki/{slug}.md",
                "---\n" + json.dumps(metadata, ensure_ascii=False) + "\n---\n" + body,
            )
            store.index_page(slug, metadata, body)
            names.append(slug)
        store.commit(f"distill {source_id}: update {','.join(names)}")
        store.db.execute(
            "UPDATE sources SET status='distilled',updated_at=? WHERE id=?",
            (now(), source_id),
        )
    return names, contradicts
