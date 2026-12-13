"""Central configuration: paths, model names, per-stage timeouts and feature flags.

Everything SFS-derived (databases, vectors, notes, eval outputs) lives under SFS_DERIVED_DIR,
which must be outside the repository (SFS terms of use).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Flags:
    """Experiment switches. Defaults = the configuration we expect to ship."""

    use_template_path: bool = True
    use_dense: bool = False  # measured and cut: C5-dense -33 vs C5 -8 (docs/experiments.md)
    use_reranker: bool = False  # on once a GPU reranker service is measured (CPU too slow for 20 pairs)
    doc_intent: bool = True  # questions about ETA / DoP / warranty search those documents (retrieval/search.py)
    json_repair: bool = False  # repair broken writer JSON (paths/rag.py). Off: in C10 it gave +3 answers but 3 new FPs
    use_en_rewrite: bool = True
    # G1 keyword rules (gates/rules.py). Off since 5 Dec 14:55: without them the 231 is unchanged (+154.0 / 7 FP) and
    # the 108-case set is 77 / 56 vs 77 / 55, so Kev's category alone decides price / shop / wind load / third-party.
    keyword_rules: bool = False
    use_llm_gate: bool = True  # the filter gate's classify_query + logprob A/B gate
    g3_router: bool = True  # G3 v2: 70B multiple-choice router + question-type classifier (gates/probes.py)
    # G3 via Kev (our fine-tuned Apertus-8B decision model, gates/probes.py run_kev) instead of three 70B calls;
    # C30 paired run: Kev 82.0 / 20 FP vs 70B 71.5 / 22 FP. Falls back to the 70B router when Kev is unreachable.
    kev_router: bool = True
    # the hybrid retriever (docling index, BGE-M3 + bge-reranker) as one more RRF list in our RAG search; its
    # service's /retrieve (engines/services/hybrid_service.py). Our search alone when it is unreachable.
    # Cross-pipeline benchmark: R@1 63/87 vs ours 29/87 on the benchmark's gold pages (docs/cross-pipeline-results.md).
    # On in the final pipeline (5 Dec 13:00): the ingestion pipeline + retrieval behind our gates and templates.
    hybrid_retriever: bool = True
    verify_8b_support: bool = True
    verify_70b_downgrade: bool = True
    support_prompt_v1: bool = False  # ablation: old lenient support prompt
    # Tier 2 research flags (off until checkpoint C2)
    thinking_pass: bool = False
    self_consistency: int = 1
    agreement_8b_70b: bool = False
    # Eval-only response cache; must stay off for the scored batch run.
    response_cache: bool = False

    @classmethod
    def from_env(cls) -> Flags:
        kw: dict[str, object] = {}
        for f in cls.__dataclass_fields__:
            raw = os.getenv(f"SFS_FLAG_{f.upper()}")
            if raw is None:
                continue
            default = getattr(cls, f)
            if isinstance(default, bool):
                kw[f] = raw.lower() in {"1", "true", "yes", "on"}
            elif isinstance(default, int):
                kw[f] = int(raw)
        return cls(**kw)  # type: ignore[arg-type]


@dataclass(frozen=True)
class Settings:
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", "https://gateway.keera.ch/api/v1"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY"))
    model_large: str = field(default_factory=lambda: _env("LLM_NAME", "apertus-v1-5-70b"))
    model_small: str = field(default_factory=lambda: _env("LLM_SMALL_NAME", "apertus-v1-5-8b"))
    # who writes RAG claims / who judges them (70B decodes ~10 tok/s on the gateway, 8B ~160 tok/s;
    # 70B prefill + 1-token logprob judging is cheap) -> ablation decides
    model_writer: str = field(default_factory=lambda: _env("SFS_WRITER_MODEL", "apertus-v1-5-8b"))
    model_judge: str = field(default_factory=lambda: _env("SFS_JUDGE_MODEL", "apertus-v1-5-70b"))
    data_dir: Path = field(default_factory=lambda: Path(_env("SFS_DATA_DIR", str(REPO_ROOT.parent / "data" / "SFS_HackApertus_Basel_2026"))))
    derived_dir: Path = field(default_factory=lambda: Path(_env("SFS_DERIVED_DIR", str(REPO_ROOT.parent / "data" / "derived"))))
    # per-stage timeouts in seconds (hard; the pipeline degrades instead of waiting)
    timeout_gate: float = 4.0
    timeout_generate: float = 45.0
    timeout_verify: float = 8.0

    @property
    def db_path(self) -> Path:
        return self.derived_dir / "sfs.db"

    @property
    def vectors_dir(self) -> Path:
        return self.derived_dir / "vectors"


SETTINGS = Settings()
FLAGS = Flags.from_env()

if REPO_ROOT in SETTINGS.derived_dir.resolve().parents or SETTINGS.derived_dir.resolve() == REPO_ROOT:
    raise RuntimeError("SFS_DERIVED_DIR must be outside the repository (SFS terms of use).")
