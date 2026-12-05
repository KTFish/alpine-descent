"""Thin OpenAI-compatible client for Apertus (Keera gateway, HF endpoint or local vLLM).

- `chat()` for generation (optionally streaming), with timing.
- `ab_gate()` for Kev-style single-token decisions read from logprobs: returns calibrated-ish
  probabilities per option, summing token variants ("A", " A", "a").
- Optional disk cache for eval reruns only (FLAGS.response_cache). Never on in the scored batch run.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openai import OpenAI

from .config import FLAGS, SETTINGS

log = logging.getLogger(__name__)

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        if not SETTINGS.llm_api_key:
            raise RuntimeError("LLM_API_KEY missing (set it in alpinedescent/.env)")
        _client = OpenAI(base_url=SETTINGS.llm_base_url, api_key=SETTINGS.llm_api_key, timeout=60, max_retries=0)
    return _client


@dataclass
class ChatResult:
    text: str
    ms: float
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached: bool = False


_CACHE_DIR = SETTINGS.derived_dir / "llm_cache"


def _cache_key(payload: dict[str, Any]) -> Path:
    h = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
    return _CACHE_DIR / f"{h}.json"


def chat(
    messages: Sequence[dict[str, Any]],
    *,
    model: str | None = None,
    max_tokens: int = 700,
    temperature: float = 0.0,
    timeout: float | None = None,
    retries: int = 1,
    **extra: Any,
) -> ChatResult:
    model = model or SETTINGS.model_large
    payload = {"model": model, "messages": list(messages), "max_tokens": max_tokens, "temperature": temperature, **extra}
    if FLAGS.response_cache:
        p = _cache_key(payload)
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            log.info("llm cache hit %s", p.name)
            return ChatResult(text=d["text"], ms=0.0, model=model, cached=True)
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        try:
            r = client().chat.completions.create(timeout=timeout or SETTINGS.timeout_generate, **payload)
            ms = (time.perf_counter() - t0) * 1000
            text = r.choices[0].message.content or ""
            res = ChatResult(
                text=text,
                ms=ms,
                model=model,
                prompt_tokens=getattr(r.usage, "prompt_tokens", None),
                completion_tokens=getattr(r.usage, "completion_tokens", None),
            )
            if FLAGS.response_cache:
                _CACHE_DIR.mkdir(parents=True, exist_ok=True)
                _cache_key(payload).write_text(json.dumps({"text": text}, ensure_ascii=False), encoding="utf-8")
            return res
        except Exception as exc:  # gateway errors: retry once, then surface
            last_exc = exc
            log.warning("chat attempt %d failed (%s): %s", attempt + 1, model, exc)
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"LLM call failed after {retries + 1} attempts: {last_exc}") from last_exc


def chat_stream(
    messages: Sequence[dict[str, Any]], *, model: str | None = None, max_tokens: int = 700, temperature: float = 0.0
) -> Iterator[str]:
    stream = client().chat.completions.create(
        model=model or SETTINGS.model_large,
        messages=list(messages),  # type: ignore[arg-type]
        max_tokens=max_tokens,
        temperature=temperature,
        stream=True,
        timeout=SETTINGS.timeout_generate,
    )
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


@dataclass
class GateResult:
    probs: dict[str, float]  # option -> probability (normalised over the options)
    top: str
    ms: float
    raw: list[tuple[str, float]]

    def p(self, option: str) -> float:
        return self.probs.get(option, 0.0)


def ab_gate(
    system: str,
    user: str,
    *,
    options: Sequence[str] = ("A", "B"),
    model: str | None = None,
    timeout: float | None = None,
) -> GateResult:
    """Single-token decision with probabilities from top_logprobs (Kev-style).

    The prompt must instruct the model to answer with exactly one of `options`.
    Token variants (leading space, lower case) are summed per option. Options missing from the
    top-k get probability mass 0 before normalisation; if no option appears, returns uniform.
    """
    model = model or SETTINGS.model_small
    t0 = time.perf_counter()
    r = client().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        max_tokens=1,
        temperature=0,
        logprobs=True,
        top_logprobs=10,
        timeout=timeout or SETTINGS.timeout_gate,
    )
    ms = (time.perf_counter() - t0) * 1000
    raw: list[tuple[str, float]] = []
    mass = {o: 0.0 for o in options}
    lp = r.choices[0].logprobs
    if lp and lp.content:
        for alt in lp.content[0].top_logprobs:
            raw.append((alt.token, alt.logprob))
            tok = alt.token.strip().upper()
            for o in options:
                if tok == o.upper():
                    mass[o] += math.exp(alt.logprob)
    total = sum(mass.values())
    if total <= 0:
        probs = {o: 1.0 / len(options) for o in options}
    else:
        probs = {o: v / total for o, v in mass.items()}
    top = max(probs, key=lambda k: probs[k])
    return GateResult(probs=probs, top=top, ms=ms, raw=raw)
