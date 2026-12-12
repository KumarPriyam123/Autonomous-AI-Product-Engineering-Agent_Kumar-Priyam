"""Knowledge retrieval.

Phase 2 ships a small keyword scorer so the agent can look things up before asking
the user. Phase 3 replaces the scorer with hybrid BM25 + embeddings; the function
signatures stay the same.

Ranking = keyword overlap (title and tags weigh more than body) x authority, and an
item whose ``effective_to`` is in the past is flagged ``outdated`` and ranked below
every current item, so an old wiki page never beats a current rule.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import KnowledgeItem

_STOP = set(
    "a an the and or of to in on for is are was were be been it this that with at by from as not no but "
    "we our you your they their i my me can could should would will just about into than then there here "
    "what which who when where why how all any some more most other such only own same so too very do does "
    "did done has have had having also get got its it's per via up out over".split()
)


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", (text or "").lower()) if len(t) > 1 and t not in _STOP]


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@dataclass
class Hit:
    item: KnowledgeItem
    score: float
    outdated: bool

    def brief(self, body_chars: int = 600) -> dict:
        it = self.item
        return {
            "id": it.id,
            "kind": it.kind,
            "title": it.title,
            "authority": it.authority,
            "source": it.source,
            "outdated": self.outdated,
            "effective_from": it.effective_from.date().isoformat() if it.effective_from else None,
            "effective_to": it.effective_to.date().isoformat() if it.effective_to else None,
            "excerpt": it.body[:body_chars] + ("..." if len(it.body) > body_chars else ""),
        }


def search(db: Session, query: str, *, kinds: list[str] | None = None, limit: int = 5) -> list[Hit]:
    q = set(tokens(query))
    if not q:
        return []
    now = datetime.now(UTC)
    stmt = select(KnowledgeItem)
    if kinds:
        stmt = stmt.where(KnowledgeItem.kind.in_(kinds))
    hits: list[Hit] = []
    for it in db.execute(stmt).scalars():
        title = set(tokens(it.title))
        tags = set(tokens(" ".join(it.tags or [])))
        body = set(tokens(it.body))
        overlap = 3 * len(q & title) + 2 * len(q & tags) + len(q & body)
        if overlap == 0:
            continue
        eff_to = _aware(it.effective_to)
        outdated = bool(eff_to and eff_to < now)
        score = overlap * (0.5 + it.authority / 100)
        if outdated:
            score *= 0.1
        hits.append(Hit(it, round(score, 3), outdated))
    hits.sort(key=lambda h: (not h.outdated, h.score), reverse=True)
    return hits[:limit]
