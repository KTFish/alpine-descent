"""Build the retrieval chunks and prepare their input for the private GPU."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np
from lingua import Language, LanguageDetectorBuilder
from resources import get_path
from src.common.codes import key
from src.ingest.checks import check_phase7
from src.ingest.manifest import _page_language, _write

FILES = ("vectors.npy", "vector_ids.npy", "vectors.meta.json")
MODEL = "BAAI/bge-m3"
MAX_LENGTH = 512
DIMENSIONS = 1024
REVISION = "sha256:d306a8e6c79eab24eb0e4eface11c3a83f78ab6a0f29922d22bee80457318aca"
_FURNITURE = {"heading", "repeated_text", "checkbox_selected", "checkbox_unselected"}
_LOGOS = {"sfs", "sfs intec", "intec", "roofcalculator", "notice", "tm", "unit manager"}
_CHUNKS = """
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY NOT NULL,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    page INTEGER,
    location TEXT,
    kind TEXT NOT NULL,
    heading TEXT,
    text TEXT NOT NULL,
    header TEXT NOT NULL,
    bboxes TEXT NOT NULL,
    product_codes TEXT NOT NULL,
    language TEXT,
    read_by TEXT NOT NULL,
    text_hash TEXT NOT NULL
)
"""
_PIECES = """
SELECT t.*, d.title, d.version, d.language AS doc_language, p.language AS page_language
FROM text_pieces t JOIN documents d USING(doc_id)
LEFT JOIN pages p ON p.doc_id=t.doc_id AND p.page=t.page
WHERE d.status='read' AND trim(t.text)<>'' AND (
    t.page IS NULL OR p.decision='read'
    OR (t.kind='warranty_line' AND p.reason='warranty_template_match')
)
ORDER BY t.doc_id,t.page,t.order_no,t.piece_id
"""


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _groups(pieces: Iterable[sqlite3.Row]) -> Iterator[list[sqlite3.Row]]:
    pending: list[sqlite3.Row] = []
    previous: tuple[str, int | None, str | None, str | None, str | None] | None = None
    size = 0
    for piece in pieces:
        if piece["kind"] in _FURNITURE or piece["text"].strip().casefold() in _LOGOS:
            continue
        group = (piece["doc_id"], piece["page"], piece["location"], piece["heading"], piece["language"])
        if piece["kind"] != "paragraph":
            if pending:
                yield pending
                pending = []
            yield [piece]
            continue
        length = len(piece["text"])
        if pending and (group != previous or size + length + 2 > 1200):
            yield pending
            pending = []
        size = size + length + 2 if pending else length
        pending.append(piece)
        previous = group
    if pending:
        yield pending


def _equivalents(db: sqlite3.Connection) -> dict[str, str]:
    aliases = {
        alias: code
        for alias, code in db.execute(
            "SELECT alias,product_code FROM product_aliases JOIN documents ON source_doc_id=doc_id "
            "WHERE instr(file_paths,'2024_002')>0"
        )
    }
    return {key(alias): code for alias, code in aliases.items() if aliases.get(code) == alias}


def _single_language(*choices: str | None) -> str | None:
    return next((item for item in choices if item and len(item) == 2 and item.isalpha()), None)


def _page_languages(db: sqlite3.Connection) -> dict[tuple[str, int | None], str]:
    detector = LanguageDetectorBuilder.from_languages(
        Language.ENGLISH, Language.GERMAN, Language.FRENCH, Language.ITALIAN
    ).build()
    groups: dict[tuple[str, int | None], list[str]] = {}
    for row in db.execute(_PIECES):
        if _single_language(row["language"], row["page_language"], row["doc_language"]):
            continue
        if row["kind"] in {"paragraph", "list_item", "caption", "footnote", "transcript", "warranty_template"}:
            groups.setdefault((row["doc_id"], row["page"]), []).append(row["text"])
    return {
        group: language
        for group, text in groups.items()
        if (language := _page_language(" ".join(text)[:15000], detector)[0])
    }


def _chunk(
    pieces: list[sqlite3.Row], equivalents: dict[str, str], page_languages: dict[tuple[str, int | None], str]
) -> tuple[Any, ...]:
    first = pieces[0]
    page = first["page"]
    language = _single_language(first["language"], first["page_language"], first["doc_language"]) or page_languages.get(
        (first["doc_id"], page)
    )
    version = first["version"]
    label = f"p. {page}" if page is not None else first["location"]
    labels = (first["title"], language, f"V{version}" if version else None, label, first["heading"])
    header = "[" + " | ".join(dict.fromkeys(item for item in labels if item)) + "]"
    body = "\n\n".join(piece["text"] for piece in pieces)
    ids = [piece["piece_id"] for piece in pieces]
    identity = json.dumps([ids, header, body], ensure_ascii=False)
    chunk_id = "c_" + hashlib.sha256(identity.encode()).hexdigest()[:32]
    boxes = [
        {"page": piece["page"], "box": json.loads(piece["bbox"])}
        for piece in pieces
        if piece["page"] is not None and piece["bbox"] is not None
    ]
    codes = {code for piece in pieces for code in json.loads(piece["product_codes"])}
    codes.update(equivalents[key(code)] for code in tuple(codes) if key(code) in equivalents)
    readers = sorted({piece["read_by"] for piece in pieces})
    return (
        chunk_id,
        first["doc_id"],
        page,
        first["location"],
        first["kind"],
        first["heading"],
        body,
        header,
        json.dumps(boxes),
        json.dumps(sorted(codes), ensure_ascii=False),
        language,
        json.dumps(readers),
        hashlib.sha256(" ".join(body.split()).encode()).hexdigest(),
    )


def input_rows(db: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    searchable = any(row[1] == "searchable" for row in db.execute("PRAGMA table_info(chunks)"))
    condition = "WHERE searchable=1" if searchable else ""
    yield from db.execute(f"SELECT chunk_id,header || char(10) || text FROM chunks {condition} ORDER BY rowid")


def input_line(chunk_id: str, text: str) -> bytes:
    return (json.dumps([chunk_id, text], ensure_ascii=False) + "\n").encode()


def _checkpoint_fingerprint(files: dict[str, str]) -> str:
    fingerprint = hashlib.sha256()
    for name, checksum in sorted(files.items()):
        fingerprint.update(name.encode("utf-8"))
        fingerprint.update(bytes.fromhex(checksum))
    return f"sha256:{fingerprint.hexdigest()}"


def prepare(index: Path, *, repo: Path | None = None) -> None:
    if not check_phase7(index, repo or index.parent):
        raise SystemExit("Phase 7 must pass before the embedding input can be built.")
    database = index / "sfs.sqlite"
    staged = index / "embedding-input.part"
    with closing(sqlite3.connect(database)) as db, db:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA user_version").fetchone()[0] == 3:
            raise SystemExit("Stage v3 from the reviewed v2 database with src.ingest.index_v3.")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        equivalents = _equivalents(db)
        languages = _page_languages(db)
        db.execute(_CHUNKS)
        db.execute("DELETE FROM chunks")
        db.executemany(
            "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_chunk(group, equivalents, languages) for group in _groups(db.execute(_PIECES))),
        )
        with staged.open("wb") as output:
            for chunk_id, passage in input_rows(db):
                output.write(input_line(chunk_id, passage))
        counts = dict(db.execute("SELECT kind,count(*) FROM chunks GROUP BY kind"))
    staged.replace(index / "embedding-input.jsonl")
    print(f"Prepared {sum(counts.values()):,} search chunks across {len(counts)} piece types.")


def verify(index: Path, source: Path) -> dict[str, Any]:
    meta = json.loads((source / FILES[2]).read_text(encoding="utf-8"))
    with closing(sqlite3.connect(index / "sfs.sqlite")) as db:
        schema_version = db.execute("PRAGMA user_version").fetchone()[0]
        hasher = hashlib.sha256()
        expected_ids = []
        for chunk_id, passage in input_rows(db):
            expected_ids.append(chunk_id)
            hasher.update(input_line(chunk_id, passage))
    if (meta["model"], meta["max_length"], meta["n"], meta["input_sha256"]) != (
        MODEL,
        MAX_LENGTH,
        len(expected_ids),
        hasher.hexdigest(),
    ) or not meta.get("revision"):
        raise SystemExit("The vector metadata does not match the current embedding input.")
    if schema_version == 3 and (
        meta.get("schema_version") != 3 or meta["revision"] != REVISION or len(meta.get("checkpoint_files", {})) != 9
    ):
        raise SystemExit("The v3 schema or pinned checkpoint does not match the vector metadata.")
    if (files := meta.get("checkpoint_files")) and _checkpoint_fingerprint(files) != meta["revision"]:
        raise SystemExit("The recorded checkpoint files do not reproduce the embedding revision.")
    ids = np.load(source / FILES[1], allow_pickle=False)
    vectors = np.load(source / FILES[0], mmap_mode="r", allow_pickle=False)
    if ids.tolist() != expected_ids or vectors.shape != (len(expected_ids), DIMENSIONS) or vectors.dtype != np.float32:
        raise SystemExit("The vector matrix or ordered chunk IDs do not match SQLite.")
    for batch in range(0, len(vectors), 4096):
        block = vectors[batch : batch + 4096]
        if not np.isfinite(block).all() or not np.allclose(np.linalg.norm(block, axis=1), 1, atol=2e-5):
            raise SystemExit("The dense index contains an invalid vector or norm.")
    return dict(meta)


def install(index: Path, staged: Path) -> None:
    meta = verify(index, staged)
    for name in FILES:
        (staged / name).replace(index / name)
    if files := meta.get("checkpoint_files"):
        _write(index / "embedding-checkpoint-files.json", json.dumps(files, indent=2) + "\n")
    compute = "The private GPU encoded the full index."
    if local_count := meta.get("n_cpu"):
        compute = f"The private GPU encoded {meta['n_gpu']:,} chunks and the workstation encoded {local_count:,}."
    with closing(sqlite3.connect(index / "sfs.sqlite")) as db:
        totals: Counter[str] = Counter(dict(db.execute("SELECT kind,count(*) FROM chunks GROUP BY kind")))
        (historical,) = db.execute(
            "SELECT count(*) FROM chunks JOIN documents USING(doc_id) WHERE is_latest=0"
        ).fetchone()
    _write(
        index / "reports" / "embedding.md",
        "\n".join(
            [
                "# Search embeddings",
                "",
                f"- {meta['n']:,} BGE-M3 vectors with {DIMENSIONS} dimensions. {compute}",
                f"- {historical:,} historical chunks remain available for dated citations.",
                f"- {meta['truncated']:,} passages exceeded {MAX_LENGTH} tokens in the dense encoder. "
                "The complete text and the individual table rows remain in SQLite.",
                "- Vector IDs, input fingerprint, dimensions, finite values and L2 norms verified against SQLite.",
                "- Retrieval constructs its BM25 index from the same chunks when it loads SQLite.",
                "",
                "| Chunk type | Count |",
                "|---|---:|",
                *(f"| {kind} | {count:,} |" for kind, count in sorted(totals.items())),
                "",
            ]
        ),
    )
    print(f"Installed {meta['n']:,} verified vectors.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "install"))
    args = parser.parse_args()
    index = Path(get_path("")).parent / "index"
    if args.action == "prepare":
        prepare(index)
    else:
        install(index, index / "embedding-results")


if __name__ == "__main__":
    main()
