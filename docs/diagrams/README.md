# Developer Pipeline Diagrams

One Markdown file per developer showing their main best-performing pipeline (or latest design when no benchmark results exist yet).

## Index

| Developer | Functional pipeline role | Status | Headline metric and dataset | Diagram |
| --- | --- | --- | --- | --- |
| Jacob | Lexical routing and citation verification | External live + benchmarked | `79/108` outcome, `38/108` grounded core (`108` dev cases, `verification.json`) | [jacob.md](jacob.md) |
| Jan | Pre-retrieval scope gating and soft-boosted BM25 | Implemented | `25/34` (`product_questions.jsonl`), `10/10` on both practice sets (`kev_evaluation.md`) | [jan.md](jan.md) |
| Ghassen | Parallel scope gate, hybrid retrieval, and multi-judge verification | Design-only | None (`origin/ghassen` design spec) | [ghassen.md](ghassen.md) |

## Authoring Rules

1. **Plain English in diagrams:** Describe what each step does in sentence case. Do not put internal experiment codenames (`Arm B`, `Standard 8`, `Clef-Flash`, `noul`, `kev_sfs_v2`) or promotional adjectives (`SOTA`, `ultra-fast`, `seamless`) inside Mermaid blocks.
2. **Traceability in headers:** Put exact file paths, model IDs, branch/commit refs, `Watched paths`, `Last verified` commit, and dataset-scoped `Benchmark` metrics in the header table above the diagram.
3. **Mermaid syntax and palette:** Follow [alpinedescent-mermaid](../../.agents/skills/alpinedescent-mermaid/SKILL.md) (`flowchart LR`, `Legend` subgraph, status colors) and [draw-mermaid](../../.agents/skills/draw-mermaid/SKILL.md) (sentence case, `"and"` instead of `&`, double-quoted labels, no parentheses inside node labels).
4. **Validation:** Run `python3 scripts/check_diagrams.py` after editing any diagram or watched pipeline file.
