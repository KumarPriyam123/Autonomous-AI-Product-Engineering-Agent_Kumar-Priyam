"""Knowledge retrieval: hybrid BM25 + optional Gemini embeddings, ranked by authority and validity.

Ranking, in order of precedence:
1. Validity. An item whose ``effective_to`` is in the past, or that a newer item supersedes, is flagged
   ``outdated`` and always ranked below every current item. An old wiki page never beats a current rule.
2. Relevance x authority. Relevance is BM25 over title (x3), tags (x2) and body, normalised to 0-1 within
   the query. When embeddings are enabled (``KNOWLEDGE_EMBEDDINGS=true`` and a Gemini key) the cosine
   similarity is blended in (60 % BM25, 40 % semantic). The blend is multiplied by ``0.5 + authority/100``,
   so a regulation (authority 95) outranks an informal note (20) of similar relevance.

Embeddings are best-effort: any error (no key, quota, network) silently falls back to BM25, so search
never fails because of the model provider.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import KnowledgeItem

log = logging.getLogger("credresolve.knowledge")

_STOP = set(
    "a an the and or of to in on for is are was were be been it this that with at by from as not no but "
    "we our you your they their i my me can could should would will just about into than then there here "
    "what which who when where why how all any some more most other such only own same so too very do does "
    "did done has have had having also get got its it's per via up out over".split()
)

K1 = 1.4
B = 0.75
FIELD_WEIGHTS = {"title": 3.0, "tags": 2.0, "body": 1.0}
SEMANTIC_WEIGHT = 0.4


def _stem(t: str) -> str:
    """Tiny suffix stripper so 'payments' matches 'payment' and 'reversed' matches 'reversal'-ish forms."""
    for suf in ("ings", "ing", "ies", "es", "ed", "s"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            return t[: -len(suf)] + ("y" if suf == "ies" else "")
    return t


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", (text or "").lower()) if len(t) > 1 and t not in _STOP]


def _terms(text: str) -> list[str]:
    return [_stem(t) for t in tokens(text)]


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@dataclass
class Hit:
    item: KnowledgeItem
    score: float
    outdated: bool
    bm25: float = 0.0
    semantic: float | None = None
    superseded_by: int | None = None

    def brief(self, body_chars: int = 600) -> dict:
        it = self.item
        out = {
            "id": it.id,
            "kind": it.kind,
            "title": it.title,
            "authority": it.authority,
            "source": it.source,
            "outdated": self.outdated,
            "effective_from": it.effective_from.date().isoformat() if it.effective_from else None,
            "effective_to": it.effective_to.date().isoformat() if it.effective_to else None,
            "score": round(self.score, 3),
            "excerpt": it.body[:body_chars] + ("..." if len(it.body) > body_chars else ""),
        }
        if self.outdated:
            out["warning"] = ("OUTDATED: no longer in force" +
                              (f" (superseded by #{self.superseded_by})" if self.superseded_by else "") +
                              ". Do not rely on it over a current item.")
        return out


# --------------------------------------------------------------------------- embeddings (optional)
_emb_cache: dict[tuple[int, int], list[float]] = {}
_emb_lock = threading.Lock()


def _embedder():
    """Return a callable texts -> vectors, or None when embeddings are off or unavailable."""
    s = get_settings()
    if not (s.knowledge_embeddings and s.gemini_api_key and s.llm_provider == "gemini"):
        return None
    try:
        from google import genai

        client = genai.Client(api_key=s.gemini_api_key)
    except Exception:  # pragma: no cover - SDK missing or bad key
        return None

    def embed(texts: list[str]) -> list[list[float]]:
        res = client.models.embed_content(model=s.llm_model_embed, contents=texts)
        return [list(e.values) for e in res.embeddings]

    return embed


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _semantic_scores(query: str, items: list[KnowledgeItem]) -> dict[int, float] | None:
    embed = _embedder()
    if embed is None or not items:
        return None
    try:
        missing = [it for it in items if (it.id, it.version) not in _emb_cache]
        if missing:
            vecs = embed([f"{it.title}\n{it.body[:2000]}" for it in missing])
            with _emb_lock:
                for it, v in zip(missing, vecs, strict=True):
                    _emb_cache[(it.id, it.version)] = v
        qv = embed([query])[0]
        return {it.id: max(0.0, _cos(qv, _emb_cache[(it.id, it.version)])) for it in items}
    except Exception as exc:
        log.warning("embedding search unavailable, using BM25 only: %s", exc)
        return None


# --------------------------------------------------------------------------- BM25
def _bm25(query_terms: list[str], docs: list[dict[str, list[str]]]) -> list[float]:
    """Field-weighted BM25 (BM25F-lite): term frequency is the weighted sum over fields."""
    n = len(docs)
    if n == 0:
        return []
    lengths = [sum(len(d[f]) * w for f, w in FIELD_WEIGHTS.items()) for d in docs]
    avg = (sum(lengths) / n) or 1.0
    df: Counter[str] = Counter()
    for d in docs:
        df.update(set(d["title"]) | set(d["tags"]) | set(d["body"]))
    out = []
    for d, length in zip(docs, lengths, strict=True):
        counts = {f: Counter(d[f]) for f in FIELD_WEIGHTS}
        score = 0.0
        for t in set(query_terms):
            tf = sum(counts[f][t] * w for f, w in FIELD_WEIGHTS.items())
            if not tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg))
        out.append(score)
    return out


def search(db: Session, query: str, *, kinds: list[str] | None = None, limit: int = 5) -> list[Hit]:
    q = _terms(query)
    if not q:
        return []
    now = datetime.now(UTC)
    stmt = select(KnowledgeItem)
    if kinds:
        stmt = stmt.where(KnowledgeItem.kind.in_(kinds))
    items = list(db.execute(stmt).scalars())
    if not items:
        return []
    # an item is superseded when another item points at it
    superseded = {it.supersedes_id: it.id for it in db.execute(
        select(KnowledgeItem).where(KnowledgeItem.supersedes_id.is_not(None))).scalars()}

    docs = [{"title": _terms(it.title), "tags": _terms(" ".join(it.tags or [])), "body": _terms(it.body)}
            for it in items]
    raw = _bm25(q, docs)
    top = max(raw) if raw else 0.0
    sem = _semantic_scores(query, items)

    hits: list[Hit] = []
    for it, b in zip(items, raw, strict=True):
        bm = b / top if top > 0 else 0.0
        s = sem.get(it.id) if sem else None
        if bm == 0 and (s is None or s < 0.55):
            continue  # no keyword overlap and not semantically close
        relevance = bm if s is None else (1 - SEMANTIC_WEIGHT) * bm + SEMANTIC_WEIGHT * s
        eff_to = _aware(it.effective_to)
        eff_from = _aware(it.effective_from)
        sup = superseded.get(it.id)
        outdated = bool((eff_to and eff_to < now) or sup or (eff_from and eff_from > now))
        score = relevance * (0.5 + it.authority / 100)
        if outdated:
            score *= 0.1
        hits.append(Hit(it, round(score, 4), outdated, bm25=round(b, 3), semantic=s, superseded_by=sup))
    hits.sort(key=lambda h: (not h.outdated, h.score), reverse=True)
    return hits[:limit]


def current_rule(db: Session, topic: str) -> tuple[Hit | None, list[Hit]]:
    """The best current business rule for a topic, plus outdated / lower-ranked related items."""
    hits = search(db, topic, kinds=["business_rule", "doc", "lesson"], limit=8)
    current = next((h for h in hits if h.item.kind == "business_rule" and not h.outdated), None)
    others = [h for h in hits if h is not current]
    return current, others
