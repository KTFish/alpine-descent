"""Encode prepared search chunks with local BGE-M3 weights on the private GPU."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

MODEL = "BAAI/bge-m3"
MAX_LENGTH = 512


def run(source: Path, checkpoint: Path, batch_size: int, schema_version: int = 2) -> None:
    with source.open("rb") as stream:
        input_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        rows: list[tuple[str, str]] = [tuple(json.loads(line)) for line in stream]
    if not rows or not torch.cuda.is_available():
        raise SystemExit("The worker needs a nonempty input and an available CUDA device.")
    tokenizer = AutoTokenizer.from_pretrained(checkpoint, local_files_only=True)
    model = AutoModel.from_pretrained(checkpoint, local_files_only=True)
    model = model.to(device="cuda", dtype=torch.float16).eval()
    print(f"Encoding {len(rows):,} chunks with local BGE-M3 weights.", flush=True)
    # Length sorting minimizes padding. Assignment by original position preserves the input order.
    order = sorted(range(len(rows)), key=lambda i: len(rows[i][1]))
    vectors = np.lib.format.open_memmap("vectors.npy.part", mode="w+", dtype=np.float32, shape=(len(rows), 1024))
    truncated = 0
    with torch.inference_mode():
        for start in range(0, len(rows), batch_size):
            positions = order[start : start + batch_size]
            texts = [rows[i][1] for i in positions]
            truncated += sum(len(tokens) > MAX_LENGTH for tokens in tokenizer(texts, verbose=False)["input_ids"])
            tokens = tokenizer(texts, padding=True, truncation=True, max_length=MAX_LENGTH, return_tensors="pt").to(
                "cuda"
            )
            cls = model(**tokens).last_hidden_state[:, 0].float()
            vectors[positions] = torch.nn.functional.normalize(cls, dim=-1).cpu().numpy()
            if start % (batch_size * 30) == 0:
                print(f"Encoded {start + len(positions):,}/{len(rows):,}", flush=True)
    vectors.flush()
    del vectors
    weights = sorted(checkpoint.glob("*.safetensors")) or sorted(checkpoint.glob("pytorch_model*.bin"))
    if not weights:
        raise SystemExit("Could not fingerprint the local BGE-M3 weights.")
    fingerprint = hashlib.sha256()
    file_hashes = {}
    for file in sorted(set(weights) | set(checkpoint.glob("*.json")) | set(checkpoint.glob("*.model"))):
        with file.open("rb") as stream:
            fingerprint.update(file.name.encode())
            checksum = hashlib.file_digest(stream, "sha256")
            fingerprint.update(checksum.digest())
        file_hashes[file.name] = checksum.hexdigest()
    np.save("vector_ids.npy", np.array([chunk_id for chunk_id, _ in rows]), allow_pickle=False)
    Path("vectors.npy.part").replace("vectors.npy")
    Path("vectors.meta.json").write_text(
        json.dumps(
            {
                "model": MODEL,
                "schema_version": schema_version,
                "revision": f"sha256:{fingerprint.hexdigest()}",
                "checkpoint_files": file_hashes,
                "max_length": MAX_LENGTH,
                "n": len(rows),
                "built_at": datetime.now(UTC).isoformat(),
                "input_sha256": input_sha,
                "truncated": truncated,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Finished {len(rows):,} vectors.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--schema-version", type=int, choices=(2, 3), default=2)
    args = parser.parse_args()
    run(args.input, args.checkpoint, args.batch_size, args.schema_version)
