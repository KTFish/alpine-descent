"""Prepare the four visually identified hardboard matrices for manual entry."""

from __future__ import annotations

import csv
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pypdfium2  # type: ignore[import-untyped]


@dataclass(frozen=True)
class Matrix:
    slug: str
    board: str
    page: int
    cases: tuple[str, ...]

    @property
    def filename(self) -> str:
        return f"2026_01_06 Hardboard pre-drilling recommendations_{self.board}_en.pdf"


def _cover_and_roof(cover: str, roof: str) -> str:
    return f"Cover board {cover} / Roof board {roof}"


_MATRICES = (
    Matrix(
        "fermacell",
        "Fermacell_PowerPanel H2O",
        2,
        (
            _cover_and_roof("10,0 mm / 12,5 mm", "–"),
            _cover_and_roof("10,0 mm / 12,5 mm", "10,0 mm / 12,5 mm"),
            _cover_and_roof("–", "10,0 mm / 12,5 mm"),
        ),
    ),
    Matrix(
        "densdeck",
        "Georgia Pacific_DensDeck",
        2,
        (
            _cover_and_roof("6,4 mm", "–"),
            _cover_and_roof("12,7 mm", "–"),
            _cover_and_roof("6,4 mm", "12,7 mm"),
            _cover_and_roof("12,7 mm", "12,7 mm"),
            _cover_and_roof("–", "12,7 mm"),
        ),
    ),
    Matrix(
        "aquapanel",
        "Knauf_Aquapanel",
        2,
        (
            _cover_and_roof("6,0 mm", "–"),
            _cover_and_roof("12,5 mm", "–"),
            _cover_and_roof("6,0 mm", "12,5 mm"),
            _cover_and_roof("12,5 mm", "12,5 mm"),
            _cover_and_roof("–", "12,5 mm"),
        ),
    ),
    Matrix("solarrock", "Rockwool_Solarrock", 1, ("Hard top layer 4,0 mm",)),
)


def matrix_for(path: PurePosixPath, page: int) -> Matrix | None:
    if path.parts[0] == "Hardboard recommendations":
        return next((matrix for matrix in _MATRICES if matrix.filename == path.name and matrix.page == page), None)
    return None


def save_page_image(pdf: pypdfium2.PdfDocument, number: int, image: Path) -> None:
    if not image.is_file():
        with closing(pdf[number - 1]) as page, closing(page.render(scale=1.5)) as bitmap:
            bitmap.to_pil().save(image)


def prepare_manual_matrices(root: Path, manifest: Path, reports: Path) -> list[str]:
    with manifest.open(encoding="utf-8", newline="") as stream:
        paths = {
            PurePosixPath(row["path"]): row["page_range"]
            for row in csv.DictReader(stream)
            if row["path"].startswith("Hardboard recommendations/")
        }
    matrices = reports / "phase2-hardboard"
    matrices.mkdir(exist_ok=True)
    entries = []
    for matrix in _MATRICES:
        path = PurePosixPath("Hardboard recommendations", matrix.filename)
        page_spec = paths.get(path, "")
        approved = [segment.partition("-") for segment in page_spec.split(";") if segment]
        if not any(int(start) <= matrix.page <= int(end or start) for start, _, end in approved):
            raise ValueError(f"The manifest must contain the hardboard matrix at {path}, page {matrix.page}.")
        source = (root / path).resolve(strict=True)
        if not source.is_relative_to(root.resolve()):
            raise ValueError(f"Hardboard source resolves outside the corpus: {path}.")
        table = matrices / f"{matrix.slug}.csv"
        with closing(pypdfium2.PdfDocument(source)) as pdf:
            save_page_image(pdf, matrix.page, matrices / f"{matrix.slug}.png")
        # Exclusive creation preserves a worksheet once a reviewer has entered values.
        if not table.exists():
            with table.open("x", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["read_by", "Fastening system", "Membrane", "Fastener material", *matrix.cases])
                for system, membranes in (
                    ("isofast® full metallic system", ("without", "with")),
                    ("isotak® sleeve system", ("without", "with")),
                    ("isoweld® full metallic system", ("without",)),
                    ("isoweld® sleeve system", ("without",)),
                ):
                    for membrane in membranes:
                        for material in ("Carbon steel", "Stainless steel"):
                            writer.writerow(["manual", system, membrane, material, *[""] * len(matrix.cases)])
        entries.append(
            f"- {matrix.board.replace('_', ' ')} p. {matrix.page} · "
            f"[CSV]({matrices.name}/{table.name}) · [Source page]({matrices.name}/{matrix.slug}.png)"
        )
    return entries
