"""Hybrid retrieval over catalog + schema cards: BM25 (lexical) + dense (Ollama embeddings),
fused with Reciprocal Rank Fusion, then re-scored by a cross-encoder reranker.

Every stage can be disabled for ablations (use_bm25 / use_dense / use_rerank / include_system).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from rank_bm25 import BM25Okapi

from ..catalog import Card, schema_cards, system_cards
from ..config import SETTINGS
from ..llm import OllamaClient

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens; identifiers are kept whole AND split on underscores
    ('n_dead_tup' -> n_dead_tup, n, dead, tup) so 'dead tuples' matches the column."""
    toks = []
    for w in re.findall(r"[a-z0-9_]+", text.lower()):
        toks.append(w)
        if "_" in w:
            toks.extend(p for p in w.split("_") if p)
    return toks


@dataclass
class RetrievalConfig:
    k: int = 6
    candidates: int = 14
    use_bm25: bool = True
    use_dense: bool = True
    use_rerank: bool = True
    include_system: bool = True
    include_schema: bool = True
    rrf_k: int = 60


@dataclass
class RetrievalResult:
    cards: list[Card]
    latency_ms: float
    scores: dict[str, float] = field(default_factory=dict)


@lru_cache(maxsize=1)
def _reranker():
    from fastembed.rerank.cross_encoder import TextCrossEncoder
    return TextCrossEncoder(model_name=SETTINGS.llm.reranker_model, cache_dir=str(SETTINGS.cache_dir / "fastembed"))


class Retriever:
    def __init__(self, dbname: str, cfg: RetrievalConfig | None = None, client: OllamaClient | None = None):
        self.cfg = cfg or RetrievalConfig()
        self.client = client or OllamaClient()
        cards: list[Card] = []
        if self.cfg.include_system:
            cards += system_cards()
        if self.cfg.include_schema:
            cards += schema_cards(dbname)
        self.cards = cards
        self._bm25 = BM25Okapi([tokenize(c.text) for c in cards]) if cards else None
        self._emb = None

    def _dense_matrix(self) -> np.ndarray:
        if self._emb is None:
            vecs = self.client.embed([f"search_document: {c.text[:2000]}" for c in self.cards])
            m = np.asarray(vecs, dtype=np.float32)
            self._emb = m / np.linalg.norm(m, axis=1, keepdims=True)
        return self._emb

    def retrieve(self, query: str) -> RetrievalResult:
        t0 = time.perf_counter()
        if not self.cards:
            return RetrievalResult([], 0.0)
        cfg = self.cfg
        rankings: list[list[int]] = []
        if cfg.use_bm25:
            s = self._bm25.get_scores(tokenize(query))
            rankings.append(list(np.argsort(-s)))
        if cfg.use_dense:
            q = np.asarray(self.client.embed([f"search_query: {query}"])[0], dtype=np.float32)
            q /= np.linalg.norm(q)
            rankings.append(list(np.argsort(-(self._dense_matrix() @ q))))
        if not rankings:  # no retriever: keep catalog order (used only by ablation sanity checks)
            rankings.append(list(range(len(self.cards))))
        fused: dict[int, float] = {}
        for r in rankings:
            for rank, idx in enumerate(r[: cfg.candidates * 2]):
                fused[idx] = fused.get(idx, 0.0) + 1.0 / (cfg.rrf_k + rank + 1)
        cand = sorted(fused, key=fused.get, reverse=True)[: cfg.candidates]
        if cfg.use_rerank and len(cand) > 1:
            scores = list(_reranker().rerank(query, [self.cards[i].text[:1500] for i in cand]))
            order = sorted(range(len(cand)), key=lambda j: scores[j], reverse=True)
            chosen = [cand[j] for j in order[: cfg.k]]
            score_map = {self.cards[cand[j]].id: float(scores[j]) for j in order[: cfg.k]}
        else:
            chosen = cand[: cfg.k]
            score_map = {self.cards[i].id: fused[i] for i in chosen}
        return RetrievalResult([self.cards[i] for i in chosen], (time.perf_counter() - t0) * 1000, score_map)
