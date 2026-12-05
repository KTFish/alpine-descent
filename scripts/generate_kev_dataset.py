"""Generate synthetic 4-language (DE/EN/FR/IT) Kev training, calibration, and dev datasets via Keera API."""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import logging
import os
import random
import re
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.doc_mapper import extract_identifiers  # noqa: E402
from src.gate import (  # noqa: E402
    DEFAULT_BASE_URL,
    LLM_API_KEY_ENV_VAR,
    LLM_BASE_URL_ENV_VAR,
    create_client,
)

logger = logging.getLogger(__name__)

DEFAULT_TEACHER_MODEL = "apertus-v1-5-70b"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "kev"
TEST_5_PATH = REPO_ROOT / "practice_set" / "SFS_test_set_5.jsonl"

LANGUAGES: tuple[Literal["DE", "EN", "FR", "IT"], ...] = ("DE", "EN", "FR", "IT")

GATE_CATEGORY_OPTIONS: dict[str, str] = {
    "technical": (
        "Technical question about SFS flat-roof fastening products, substrates, "
        "installation, approvals, warranties, or product data."
    ),
    "commercial": "Pricing, price lists, quotes, stock, delivery, ordering, EAN codes, or webshop/SAP requests.",
    "wind_calc": "Building-specific wind-load calculations (e.g., kN/m2, building height, wind zones, fasteners/m2).",
    "out_of_portfolio": (
        "Non-SFS products such as insulation boards, roof membranes, competitor products, "
        "or topics outside SFS flat-roof fastening."
    ),
    "off_topic": "Random chatter or questions unrelated to flat-roof construction.",
    "underspecified": (
        "In-domain compatibility or rule question using only generic nouns (e.g., 'the sleeve', 'our screw') "
        "with no product code, system family, or cover-board brand."
    ),
}

NOUL_CARD_SPECS: dict[str, str] = {
    "about_fastener": "Does the query ask about SFS fasteners / screws (e.g., BS-6,1, BS-4,8, DT-4,8, TI-T25-6,3)?",
    "about_sleeve": "Does the query ask about fastening sleeves / tubes (e.g., isotak, ASTL, RP50n, FI-R-20n)?",
    "about_stress_plate": "Does the query ask about stress plates / washers (e.g., FI-P, BSA-P)?",
    "about_isoweld": "Does the query ask about the isoweld induction-welding field fastening system or pull-through?",
    "about_tools": "Does the query ask about setting tools, screwdrivers, RPM, battery/wattage, or site installation?",
    "about_sika": "Does the query ask about Sika private-label fastening products?",
    "needs_system_overview": (
        "Does the query ask for a system comparison (isofast/isotak/isoweld), portfolio overview, "
        "or general steel/wood/concrete substrate compatibility?"
    ),
    "needs_catalogues": "Does the query ask for product catalogues or general range/packaging listings?",
    "needs_operating_instructions": "Does the query ask for tool operating manuals or device handling instructions?",
    "needs_warranty": "Does the query ask about product or system warranties (e.g., 10/15/20-year warranty)?",
    "needs_compliance_dop_eta": (
        "Does the query ask about Declarations of Performance (DoP) or European Technical Assessments (ETA)?"
    ),
    "needs_fm_coc_epd": (
        "Does the query ask about FM Approvals (FM CoC) or Environmental Product Declarations (EPD)?"
    ),
    "needs_hardboard": (
        "Does the query ask about cover-board / hardboard pre-drilling rules "
        "(e.g., Knauf Aquapanel, DensDeck, PowerPanel H2O, Solarrock)?"
    ),
    "needs_safety_factors_ym": "Does the query ask about partial safety factors Ym or design resistance factors?",
    "needs_fr_infos": "Does the query ask about Flat Roofing (FR) technical bulletins or special application notes?",
}

ALL_NOUL_KEYS: tuple[str, ...] = tuple(NOUL_CARD_SPECS.keys())

TARGET_DESCRIPTIONS: dict[str, str] = {
    "commercial": "Out-of-scope commercial query asking about price, discount, stock, lead time, EAN, or ordering.",
    "wind_calc": (
        "Out-of-scope wind-load calculation query asking how many fasteners/m2 or spacing "
        "for a specific building height, roof zone, or kN/m2 wind suction."
    ),
    "out_of_portfolio": (
        "Out-of-portfolio query asking if SFS supplies roofing membranes, PIR/mineral-wool insulation, "
        "or competitor fasteners."
    ),
    "off_topic": "Completely off-topic query unrelated to flat roofs or construction.",
    "underspecified": (
        "Underspecified in-domain query using ONLY vague or generic nouns (e.g., 'the sleeve', 'your screw', "
        "'this plate', 'that tool') with NO specific SKU code, NO system name (isofast/isotak/isoweld), "
        "NO board brand, and NO substrate comparison—like 'Does the sleeve fit our screw?'."
    ),
    "implicit_technical": (
        "Broad or implicit technical flat-roof fastening question where specific SKU/doc-class cards "
        "are mostly false or only system overview applies."
    ),
    **NOUL_CARD_SPECS,
}

SYSTEM_PROMPT = (
    "You generate realistic user queries for an SFS Group Schweiz AG flat-roof fastening technical assistant.\n"
    "Users are roofers, site engineers, and planners asking in German (DE), English (EN), French (FR), "
    "or Italian (IT).\n"
    "Domain context (do NOT invent fake internal document quotes):\n"
    "- System families: isofast (full metallic seam), isotak (sleeve seam), isoweld (induction welding field).\n"
    "- Example fasteners: BS-6,1, BS-4,8, DT-4,8, TI-T25-6,3. Sleeves: ASTL, RP50n, FI-R-20n. "
    "Stress plates: FI-P, BSA-P.\n"
    "- Cover boards: Knauf Aquapanel, DensDeck, PowerPanel H2O, Solarrock.\n"
    "- Substrates: steel deck, wood/timber, concrete.\n\n"
    "Output ONLY a JSON object with key \"items\" containing a list of objects, each with:\n"
    "- \"language\": \"DE\" | \"EN\" | \"FR\" | \"IT\"\n"
    "- \"query\": natural, realistic question in that language (1-2 sentences, varied phrasing)\n"
    "- \"gate_category\": one of [technical, commercial, wind_calc, out_of_portfolio, off_topic, underspecified]\n"
    "- \"noul_true\": list of applicable card names from the 15 noul cards (empty list [] if gate_category != "
    "\"technical\").\n"
)


class GeneratedItem(BaseModel):
    """Validated generated query and labels."""

    language: Literal["DE", "EN", "FR", "IT"]
    query: str = Field(min_length=5, max_length=600)
    gate_category: Literal[
        "technical",
        "commercial",
        "wind_calc",
        "out_of_portfolio",
        "off_topic",
        "underspecified",
    ]
    noul_true: list[str] = Field(default_factory=list)
    batch_key: str = ""


def normalize_query(text: str) -> str:
    """Normalize query text for deduplication and holdout checking."""
    return re.sub(r"\s+", " ", text.strip().lower())


def load_test5_hashes(path: Path) -> set[str]:
    """Load normalized SHA-256 hashes of held-out test_5 queries without exposing text."""
    if not path.exists():
        return set()
    hashes: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            q = row.get("Question", "")
            if q:
                hashes.add(hashlib.sha256(normalize_query(q).encode("utf-8")).hexdigest())
    return hashes


def to_kev_record(item: GeneratedItem) -> dict[str, Any]:
    """Convert a validated GeneratedItem into kev.train SystemOne JSONL format."""
    questions: dict[str, Any] = {
        "gate_category": {
            "type": "choice",
            "instructions": (
                "Classify the user query for the SFS flat-roof fastening assistant into one primary category."
            ),
            "criteria": GATE_CATEGORY_OPTIONS,
            "label": item.gate_category,
        }
    }
    if item.gate_category == "technical":
        true_set = set(item.noul_true)
        for card_id, instructions in NOUL_CARD_SPECS.items():
            questions[card_id] = {
                "type": "noul",
                "instructions": instructions,
                "label": card_id in true_set,
            }
    return {
        "state": {"query": item.query.strip()},
        "questions": questions,
    }


def enrich_noul_labels(query: str, noul_true: list[str]) -> list[str]:
    """Deterministically enforce Q6 identifier -> noul card consistency on technical queries."""
    tags = set(noul_true)
    ids = extract_identifiers(query)
    if ids.board_brands:
        tags.add("needs_hardboard")
    for code in ids.product_codes:
        upper = code.upper()
        if upper.startswith(("BS-", "DT-", "TI-", "SR-", "SXC", "SXW", "TDB")):
            tags.add("about_fastener")
        elif upper.startswith(("ASTL", "RP", "FI-R")):
            tags.add("about_sleeve")
        elif upper.startswith(("FI-P", "BSA-P")):
            tags.add("about_stress_plate")
    lower_q = query.lower()
    if "isoweld" in lower_q:
        tags.add("about_isoweld")
    if "isotak" in lower_q:
        tags.add("about_sleeve")
    if "sika" in lower_q:
        tags.add("about_sika")
    return sorted(tags)


def generate_batch(
    client: OpenAI,
    model: str,
    target: str,
    languages: tuple[str, ...],
    count_per_lang: int,
    batch_idx: int,
) -> list[GeneratedItem]:
    """Call Keera API to generate a batch of labelled queries for one target."""
    is_noul = target in NOUL_CARD_SPECS
    is_implicit = target == "implicit_technical"
    target_desc = TARGET_DESCRIPTIONS[target]
    batch_key = f"{target}:{batch_idx}"

    if is_noul:
        guidance = (
            f"All items MUST have gate_category=\"technical\" and MUST include \"{target}\" in noul_true. "
            f"Also include EVERY other applicable noul card from {list(ALL_NOUL_KEYS)} in noul_true "
            "(for example, if a query asks about warranty for isoweld, include BOTH needs_warranty and "
            "about_isoweld). Only include needs_safety_factors_ym if the query explicitly asks about "
            "partial safety factors Ym, and only include needs_fr_infos if it asks about FR Info bulletins. "
            "Do NOT include wind-load/zone calculations (those belong to wind_calc). "
            "Note: BS-6,1 / BS-4,8 / DT-4,8 / TI-T25-6,3 are screws (sold by piece, not rolls); "
            "FI-R-20n / ASTL / RP50n are sleeves."
        )
    elif is_implicit:
        guidance = (
            "All items MUST have gate_category=\"technical\" and ask broad/implicit questions where "
            "noul_true is empty [] or only [\"needs_system_overview\"]. "
            "Do NOT include wind-load/zone calculations."
        )
    else:
        guidance = f"All items MUST have gate_category=\"{target}\" and noul_true=[]."

    user_prompt = (
        f"Target focus: {target} — {target_desc}\n"
        f"Languages to generate: {', '.join(languages)} ({count_per_lang} distinct query/queries per language).\n"
        f"Variation seed: batch-{batch_idx}.\n"
        f"Rules: {guidance}\n"
        "Use natural, diverse phrasing (questions from installers, engineers, or buyers). "
        "Do NOT copy the examples verbatim."
    )

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.8,
        max_tokens=2000,
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    payload = json.loads(content)
    raw_items = payload.get("items", [])
    if not isinstance(raw_items, list):
        return []

    valid: list[GeneratedItem] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        raw["batch_key"] = batch_key
        # Enforce target constraints deterministically where appropriate
        if is_noul:
            raw["gate_category"] = "technical"
            noul_list = [k for k in raw.get("noul_true", []) if k in NOUL_CARD_SPECS]
            if target not in noul_list:
                noul_list.append(target)
            raw["noul_true"] = enrich_noul_labels(str(raw.get("query", "")), noul_list)
        elif not is_implicit:
            raw["gate_category"] = target
            raw["noul_true"] = []
        else:
            raw["gate_category"] = "technical"
            noul_list = [k for k in raw.get("noul_true", []) if k in NOUL_CARD_SPECS]
            raw["noul_true"] = enrich_noul_labels(str(raw.get("query", "")), noul_list)

        try:
            valid.append(GeneratedItem.model_validate(raw))
        except ValidationError as exc:
            logger.debug("Skipping invalid generated item: %s", exc)
    return valid


def split_records(
    items: list[GeneratedItem],
    seed: int = 42,
) -> tuple[list[GeneratedItem], list[GeneratedItem], list[GeneratedItem]]:
    """Split items into ~70% train, 15% calib, 15% dev grouped by batch_key to prevent translation leakage."""
    rng = random.Random(seed)
    groups: dict[str, list[GeneratedItem]] = {}
    for idx, item in enumerate(items):
        key = item.batch_key or f"row:{idx}"
        groups.setdefault(key, []).append(item)

    # Group batch_keys by primary gate_category for stratified splitting
    cat_groups: dict[str, list[list[GeneratedItem]]] = {}
    for group in groups.values():
        cat = group[0].gate_category
        cat_groups.setdefault(cat, []).append(group)

    train: list[GeneratedItem] = []
    calib: list[GeneratedItem] = []
    dev: list[GeneratedItem] = []

    for group_list in cat_groups.values():
        rng.shuffle(group_list)
        n = len(group_list)
        if n < 3:
            for g in group_list:
                train.extend(g)
            continue
        n_calib = max(1, round(n * 0.15))
        n_dev = max(1, round(n * 0.15))
        for g in group_list[:n_calib]:
            calib.extend(g)
        for g in group_list[n_calib : n_calib + n_dev]:
            dev.extend(g)
        for g in group_list[n_calib + n_dev :]:
            train.extend(g)

    rng.shuffle(train)
    rng.shuffle(calib)
    rng.shuffle(dev)
    return train, calib, dev


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write a list of dicts to a JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def summarize_dataset(items: list[GeneratedItem]) -> dict[str, Any]:
    """Compute counts by language, Group A category, and Group B/C noul positives."""
    by_lang: dict[str, int] = {lang: 0 for lang in LANGUAGES}
    by_cat: dict[str, int] = {cat: 0 for cat in GATE_CATEGORY_OPTIONS}
    noul_pos: dict[str, int] = {card: 0 for card in ALL_NOUL_KEYS}

    for item in items:
        by_lang[item.language] += 1
        by_cat[item.gate_category] += 1
        for card in item.noul_true:
            noul_pos[card] += 1

    return {
        "total": len(items),
        "by_language": by_lang,
        "by_gate_category": by_cat,
        "noul_positives": noul_pos,
    }


def load_partial_batches(path: Path) -> tuple[set[str], list[GeneratedItem]]:
    """Load previously saved partial batch results from JSONL."""
    if not path.exists():
        return set(), []
    done_keys: set[str] = set()
    items: list[GeneratedItem] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            key = row.get("batch_key", "")
            if key:
                done_keys.add(key)
            for raw in row.get("items", []):
                try:
                    items.append(GeneratedItem.model_validate(raw))
                except ValidationError:
                    continue
    return done_keys, items


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Kev 4-language dataset via Keera API.")
    parser.add_argument("--mode", choices=("pilot", "full"), default="pilot")
    parser.add_argument("--model", default=DEFAULT_TEACHER_MODEL)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--per-target-per-lang", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--fresh", action="store_true", help="Ignore existing partial_batches.jsonl.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv()

    api_key = os.getenv(LLM_API_KEY_ENV_VAR, "").strip()
    base_url = os.getenv(LLM_BASE_URL_ENV_VAR, DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
    if not api_key:
        logger.error("Missing %s in environment or .env", LLM_API_KEY_ENV_VAR)
        return 1

    client = create_client(api_key=api_key, base_url=base_url, timeout=120.0, max_retries=1)
    test5_hashes = load_test5_hashes(TEST_5_PATH)

    if args.mode == "pilot":
        targets = ["commercial", "underspecified", "about_fastener", "needs_warranty"]
        batches_per_target = 1
        count_per_lang = args.per_target_per_lang or 1
    else:
        targets = list(TARGET_DESCRIPTIONS.keys())
        per_lang = args.per_target_per_lang or 16
        # Generate 4 items per language per batch so prompts stay crisp and diverse
        count_per_lang = min(4, per_lang)
        batches_per_target = max(1, (per_lang + count_per_lang - 1) // count_per_lang)

    out_dir: Path = args.out_dir / args.mode if args.mode == "pilot" else args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    partial_path = out_dir / "partial_batches.jsonl"
    if args.fresh and partial_path.exists():
        partial_path.unlink()

    done_keys, preloaded_items = load_partial_batches(partial_path)
    all_jobs: list[tuple[str, int]] = [
        (target, b_idx) for target in targets for b_idx in range(batches_per_target)
    ]
    pending_jobs = [(t, b) for t, b in all_jobs if f"{t}:{b}" not in done_keys]

    logger.info(
        "Starting %s generation with %s: %d pending jobs (%d already saved, %d total)",
        args.mode,
        args.model,
        len(pending_jobs),
        len(done_keys),
        len(all_jobs),
    )

    seen_norm: set[str] = set()
    collected: list[GeneratedItem] = []
    for item in preloaded_items:
        norm = normalize_query(item.query)
        q_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        if q_hash not in test5_hashes and norm not in seen_norm:
            seen_norm.add(norm)
            collected.append(item)

    file_lock = threading.Lock()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        future_map = {
            pool.submit(generate_batch, client, args.model, target, LANGUAGES, count_per_lang, b_idx): (
                target,
                b_idx,
            )
            for target, b_idx in pending_jobs
        }
        completed = 0
        for future in cf.as_completed(future_map):
            target, b_idx = future_map[future]
            batch_key = f"{target}:{b_idx}"
            try:
                batch = future.result()
            except Exception as exc:
                logger.warning("Batch (%s, %d) failed: %s", target, b_idx, exc)
                continue

            with file_lock:
                with partial_path.open("a", encoding="utf-8") as p_handle:
                    p_handle.write(
                        json.dumps(
                            {"batch_key": batch_key, "items": [i.model_dump() for i in batch]},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                for item in batch:
                    norm = normalize_query(item.query)
                    q_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
                    if q_hash in test5_hashes or norm in seen_norm:
                        continue
                    seen_norm.add(norm)
                    collected.append(item)
                completed += 1
                if completed % 10 == 0 or completed == len(pending_jobs):
                    logger.info(
                        "Progress: %d/%d new batches saved (%d unique records total)",
                        completed,
                        len(pending_jobs),
                        len(collected),
                    )

    train_items, calib_items, dev_items = split_records(collected, seed=args.seed)

    write_jsonl(out_dir / "meta.jsonl", [item.model_dump() for item in collected])
    write_jsonl(out_dir / "train.jsonl", [to_kev_record(item) for item in train_items])
    write_jsonl(out_dir / "calib.jsonl", [to_kev_record(item) for item in calib_items])
    write_jsonl(out_dir / "dev.jsonl", [to_kev_record(item) for item in dev_items])

    summary = summarize_dataset(collected)
    summary["splits"] = {"train": len(train_items), "calib": len(calib_items), "dev": len(dev_items)}
    with (out_dir / "summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    logger.info("Wrote %d unique records to %s", len(collected), out_dir)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
