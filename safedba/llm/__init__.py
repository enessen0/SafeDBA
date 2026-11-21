"""Ollama client with deterministic options and a persistent response cache.

Cache key = sha256(model, messages, options). Cached entries keep the originally measured latency
and token counts, so re-running an experiment reproduces both outputs and timing metrics.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass

import httpx

from ..config import SETTINGS


@dataclass
class LLMResponse:
    text: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    cached: bool
    model: str


class _Cache:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS llm (k TEXT PRIMARY KEY, v TEXT)")
        self._db.execute("CREATE TABLE IF NOT EXISTS emb (k TEXT PRIMARY KEY, v TEXT)")
        self._lock = threading.Lock()

    def get(self, table, k):
        with self._lock:
            r = self._db.execute(f"SELECT v FROM {table} WHERE k = ?", (k,)).fetchone()
        return json.loads(r[0]) if r else None

    def put(self, table, k, v):
        with self._lock:
            self._db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?, ?)", (k, json.dumps(v)))
            self._db.commit()


_cache = _Cache(SETTINGS.cache_dir / "llm_cache.sqlite")


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class OllamaClient:
    def __init__(self, model: str | None = None, base_url: str | None = None, use_cache: bool = True):
        self.model = model or SETTINGS.llm.model
        self.base_url = (base_url or SETTINGS.llm.base_url).rstrip("/")
        self.use_cache = use_cache
        self._http = httpx.Client(timeout=SETTINGS.llm.timeout_s)

    def chat(self, messages: list[dict], temperature: float | None = None, seed: int | None = None,
             num_predict: int = 512, num_ctx: int | None = None) -> LLMResponse:
        options = {
            "temperature": SETTINGS.llm.temperature if temperature is None else temperature,
            "seed": SETTINGS.llm.seed if seed is None else seed,
            "num_ctx": num_ctx or SETTINGS.llm.num_ctx,
            "num_predict": num_predict,
            "top_p": 1.0 if (temperature or 0) == 0 else 0.95,
        }
        k = _key(self.model, messages, options)
        if self.use_cache and (hit := _cache.get("llm", k)):
            return LLMResponse(**{**hit, "cached": True})
        t0 = time.perf_counter()
        r = self._http.post(f"{self.base_url}/api/chat", json={
            "model": self.model, "messages": messages, "stream": False, "options": options, "keep_alive": "30m"})
        r.raise_for_status()
        data = r.json()
        resp = LLMResponse(
            text=data["message"]["content"], latency_ms=(time.perf_counter() - t0) * 1000,
            prompt_tokens=data.get("prompt_eval_count", 0), completion_tokens=data.get("eval_count", 0),
            cached=False, model=self.model)
        if self.use_cache:
            _cache.put("llm", k, {**resp.__dict__, "cached": False})
        return resp

    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        model = model or SETTINGS.llm.embed_model
        out: list[list[float] | None] = [None] * len(texts)
        todo = []
        for i, t in enumerate(texts):
            hit = _cache.get("emb", _key(model, t))
            if hit is not None:
                out[i] = hit
            else:
                todo.append(i)
        for start in range(0, len(todo), 32):
            batch = todo[start:start + 32]
            r = self._http.post(f"{self.base_url}/api/embed", json={
                "model": model, "input": [texts[i] for i in batch], "keep_alive": "30m"})
            r.raise_for_status()
            for i, v in zip(batch, r.json()["embeddings"]):
                out[i] = v
                _cache.put("emb", _key(model, texts[i]), v)
        return out  # type: ignore[return-value]
