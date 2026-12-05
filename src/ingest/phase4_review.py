"""Render a reproducible sample of selected Phase 4 tables next to the source pages."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from html import escape
from pathlib import Path, PurePosixPath
from random import Random

import pypdfium2  # type: ignore[import-untyped]
from src.ingest.hardboard import save_page_image
from src.ingest.manifest import _write
from src.ingest.metadata import PlanMismatch
from src.ingest.pdf_tables import TableRows
from src.ingest.table_review import _html_rows

_SEED = 20261204


@dataclass(frozen=True)
class TablePage:
    path: PurePosixPath
    sha256: str
    page: int
    tables: list[TableRows]


def render_table_sample(root: Path, reports: Path, pages: dict[str, list[TablePage]]) -> int:
    rng = Random(_SEED)
    images = reports / "phase4-review-pages"
    images.mkdir(exist_ok=True)
    sections = []
    sample_count = 0
    for folder, population in sorted(pages.items()):
        sampled = rng.sample(population, min(2, len(population)))
        sample_count += len(sampled)
        sections.append(f"<h2>{escape(folder)}</h2>")
        sections.append(f"<p>{len(sampled)} sampled of {len(population)} pages with selected tables.</p>")
        for sample in sampled:
            path = (root / sample.path).resolve(strict=True)
            if not path.is_relative_to(root) or path.relative_to(root).parts[0] != sample.path.parts[0]:
                raise PlanMismatch(f"Sample source resolves outside its approved folder: {sample.path}")
            name = f"{sample.sha256}-{sample.page}.png"
            with closing(pypdfium2.PdfDocument(path)) as pdf:
                save_page_image(pdf, sample.page, images / name)
            image = f"{images.name}/{name}"
            tables = "".join(f"<h4>{escape(table.read_by)}</h4>{_html_rows(table)}" for table in sample.tables)
            sections.append(
                f'<section data-page="{sample.page}"><h3>{escape(sample.path.as_posix())} · p. {sample.page}</h3>'
                f'<div class="comparison"><div><h4>Source PDF page</h4><a href="{image}">'
                f'<img loading="lazy" src="{image}" alt="Original PDF page {sample.page}"></a></div>'
                f'<div class="tables"><h4>Selected tables</h4>{tables}</div></div></section>'
            )
    start = f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Phase 4 table review sample</title>
<style>
body {{font: 15px system-ui,sans-serif; color:#182226; margin:2rem}}
section {{border:1px solid #abb5bd; padding:1rem; margin:0 0 1.5rem}}
.comparison {{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:1.25rem;align-items:start}}
.tables {{overflow:auto}} img {{max-width:100%; border:1px solid #cbd3d8}}
table {{border-collapse:collapse;margin-bottom:1.5rem}}
td,th {{border:1px solid #aeb8bd; padding:.35rem .5rem;text-align:left}}
th {{background:#e8eff3}} @media(max-width:760px) {{.comparison {{grid-template-columns:1fr}}}}
</style>
<h1>Phase 4 table review sample</h1>
<p>Random seed {_SEED}. Select a page image to inspect it at full size.</p>
"""
    _write(reports / "phase4-table-sample.html", start + "\n".join(sections) + "\n</html>")
    return sample_count
