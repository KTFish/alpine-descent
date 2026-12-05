"""Run the local Docling sample for the phase 2 table review."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from time import perf_counter
from typing import TYPE_CHECKING, Literal

from resources import get_path
from src.doc_mapper import CORPUS_ROOT_ELEMENT
from src.ingest.hardboard import prepare_manual_matrices

if TYPE_CHECKING:
    from docling.datamodel.document import ConversionResult
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter

_SAMPLE = (
    ("BS-6.1_Product Sheet_EN_V3.01.pdf", "2"),
    ("BS-6,1_Declaration of Performance.pdf", "3"),
    ("ETA 23-0859-v2-2026-04-14.pdf", "5-8"),
    ("ETA 23-0859-v2-2026-04-14.pdf", "31-38"),
    ("SFS_Flachdach_Katalog_2025_DE_WEB.pdf", "192"),
    ("2026_01_06 Hardboard pre-drilling recommendations_Knauf_Aquapanel_en.pdf", "2"),
    ("FR_Info 2024-003_Minimum and maximum fastener distance.pdf", "1-3"),
)


@dataclass(frozen=True)
class Sample:
    path: PurePosixPath
    sha256: str
    start: int
    end: int

    @property
    def pages(self) -> range:
        return range(self.start, self.end + 1)

    @property
    def artifact(self) -> str:
        return f"{self.sha256}.p{self.start}-{self.end}"


def _page_range(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", value)
    if not match:
        raise ValueError(f"Invalid page range {value!r}.")
    start, end = int(match[1]), int(match[2] or match[1])
    if end < start:
        raise ValueError(f"Reversed page range {value!r}.")
    return start, end


def select_samples(manifest: Path, only: list[str] | None) -> list[Sample]:
    with manifest.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    requested = _SAMPLE if only is None else tuple(tuple(item.rsplit(":", 1)) for item in only)
    samples: list[Sample] = []
    for request in requested:
        if len(request) != 2:
            raise ValueError("Each --only entry must be PATH:PAGES.")
        query, pages = request
        matches = [row for row in rows if query in (row["path"], PurePosixPath(row["path"]).name)]
        if len(matches) != 1:
            raise ValueError(f"Expected one approved manifest entry for {query!r}. Found {len(matches)}.")
        row = matches[0]
        path = PurePosixPath(row["path"])
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.suffix.lower() != ".pdf"
            or any(part.casefold() == "practice_set" for part in path.parts)
            or path.name.casefold().startswith("sfs_test_set_5.")
            or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"])
        ):
            raise ValueError(f"Invalid sample manifest entry for {query!r}.")
        start, end = _page_range(pages)
        ranges = [_page_range(value) for value in row["page_range"].split(";")]
        if not all(any(first <= page <= last for first, last in ranges) for page in range(start, end + 1)):
            raise ValueError(f"Pages {pages} of {query!r} are outside the approved manifest.")
        samples.append(Sample(path, row["sha256"], start, end))
    if len(set(samples)) != len(samples):
        raise ValueError("A PDF page range was requested twice.")
    return samples


def pdf_options(device: Literal["cpu", "cuda"] = "cpu", model_artifacts: Path | None = None) -> PdfPipelineOptions:
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.pipeline_options import (
        HeadingHierarchyOptions,
        OcrMode,
        PdfPipelineOptions,
        RapidOcrOptions,
        TableStructureOptions,
    )

    return PdfPipelineOptions(
        artifacts_path=model_artifacts,
        do_ocr=True,
        ocr_options=RapidOcrOptions(mode=OcrMode.DEFAULT, backend="onnxruntime", lang=["iso:de"]),
        do_table_structure=True,
        table_structure_options=TableStructureOptions(do_cell_matching=True),
        heading_hierarchy_options=HeadingHierarchyOptions(enabled=True),
        generate_parsed_pages=True,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice(device), num_threads=4),
    )


def _create_converter(device: Literal["cpu", "cuda"], model_artifacts: Path) -> DocumentConverter:
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter, PdfFormatOption

    if not model_artifacts.is_dir():
        raise FileNotFoundError(f"Local Docling checkpoints are missing at {model_artifacts}.")
    if device == "cuda":
        from torch import cuda

        if not cuda.is_available():
            raise RuntimeError("CUDA was requested. Use a CUDA-enabled PyTorch install and a visible NVIDIA GPU.")
    converter = DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options(device, model_artifacts))},
    )
    converter.initialize_pipeline(InputFormat.PDF)
    return converter


def _save_ocr_cells(result: ConversionResult, destination: Path) -> None:
    cells = {
        str(page.page_no): [
            {"text": cell.text, "bbox": cell.to_bounding_box().to_top_left_origin(page.size.height).as_tuple()}
            for cell in page.cells
            if cell.from_ocr
        ]
        for page in result.pages
        if page.size is not None
    }
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(cells, ensure_ascii=False), encoding="utf-8")
    temporary.replace(destination)


_REVIEW_HTML = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SFS Docling sample review</title><style>
body { margin: 1.5rem; font: 1rem system-ui; color: #192027; background: #f6f7f9; }
section { border-top: 2px solid #bac2c9; padding: 1rem 0; }
.comparison { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; }
.comparison > div { min-width: 0; overflow: auto; }
img { width: 100%; height: auto; } table { border-collapse: collapse; background: white; }
td, th { padding: .35rem; border: 1px solid #64727d; } pre { white-space: pre-wrap; }
details { margin-top: 1rem; } @media (max-width: 900px) { .comparison { grid-template-columns: 1fr; } }
</style><h1>SFS Docling sample review</h1>
<p><a href="#eta-table-2">ETA Annex 2 Table 2</a></p>
<p>Click a PDF preview to enlarge it. Compare row values against the source before approving flagged pages.</p>
"""


def run_sample(root: Path, output: Path, samples: list[Sample], device: Literal["cpu", "cuda"]) -> bool:
    from docling.datamodel.base_models import ConversionStatus
    from docling_core.types.doc.document import DoclingDocument
    from src.ingest.table_review import review_sample

    reports = output / "reports"
    report_stem = "phase2" if device == "cpu" else "phase2-node"
    images = reports / f"{report_stem}-pages"
    parsed = output / "parsed" if device == "cpu" else output / "parsed" / "cuda-sample"
    model_artifacts = output / "model-cache" / "docling" / "models"
    for folder in (images, parsed):
        folder.mkdir(parents=True, exist_ok=True)
    errors = []
    sections: list[str] = []
    details = []
    model_seconds = 0.0
    parse_seconds = 0.0
    parsed_pages = 0
    reused_pages = 0
    tables = 0
    digital_tables = 0
    fallbacks = 0
    pieces = 0
    cleaned_markers = 0
    disagreements: list[str] = []
    ocr_issues: list[str] = []
    manual: list[str] = []
    try:
        manual = prepare_manual_matrices(root, output / "manifest.csv", reports)
    except (OSError, ValueError) as exc:
        errors.append(f"Hardboard worksheets · {type(exc).__name__}: {exc}")
    converter: DocumentConverter | None = None
    for sample in samples:
        name = sample.path.as_posix()
        cache = parsed / f"{sample.artifact}.json"
        ocr_cache = parsed / f"{sample.artifact}.ocr.json"
        try:
            source = (root / sample.path).resolve(strict=True)
            if not source.is_relative_to(root.resolve()):
                raise ValueError("PDF resolves outside the corpus.")
            with source.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != sample.sha256:
                raise ValueError("PDF fingerprint differs from the manifest.")
            if cache.is_file() and ocr_cache.is_file():
                document = DoclingDocument.load_from_json(cache)
                reused_pages += len(sample.pages)
                timing = "cached"
            else:
                if converter is None:
                    started = perf_counter()
                    converter = _create_converter(device, model_artifacts)
                    model_seconds = perf_counter() - started
                started = perf_counter()
                result = converter.convert(source, page_range=(sample.start, sample.end), raises_on_error=False)
                elapsed = perf_counter() - started
                if result.status != ConversionStatus.SUCCESS:
                    raise RuntimeError(f"Docling returned {result.status.value} with {len(result.errors)} errors.")
                document = result.document
                if set(document.pages) != set(sample.pages):
                    raise RuntimeError(f"Docling returned pages {sorted(document.pages)}.")
                temporary = cache.with_suffix(".tmp")
                document.save_as_json(temporary)
                temporary.replace(cache)
                _save_ocr_cells(result, ocr_cache)
                parse_seconds += elapsed
                parsed_pages += len(sample.pages)
                timing = f"{elapsed:.2f} s"
            if set(document.pages) != set(sample.pages):
                raise RuntimeError(f"Cached Docling document has pages {sorted(document.pages)}.")
            review = review_sample(
                sample.path,
                source,
                document,
                sample.pages,
                images,
                sample.artifact,
                ocr_cache,
                parsed / f"{sample.artifact}.review.json",
            )
            sections.extend(review.sections)
            tables += review.docling_count
            digital_tables += review.digital_count
            fallbacks += review.fallback_count
            pieces += review.piece_count
            cleaned_markers += review.marker_count
            disagreements.extend(review.disagreements)
            ocr_issues.extend(review.ocr_issues)
            details.append(
                f"| {name} | {sample.start}–{sample.end} | {review.digital_count} | "
                f"{review.docling_count} | {timing} | `{cache.name}` |"
            )
            print(f"Completed {name} pages {sample.start}-{sample.end} ({timing})", flush=True)
        except Exception as exc:
            errors.append(f"{name}, pages {sample.start}–{sample.end} · {type(exc).__name__}: {exc}")
            print(f"Sample failed for {name}: {type(exc).__name__}", flush=True)
    review_name = f"{report_stem}-tables.html"
    (reports / review_name).write_text(_REVIEW_HTML + "\n".join(sections) + "</html>\n", encoding="utf-8")
    eta_review_name = f"{report_stem}-eta-table2.html"
    eta_section = next((section for section in sections if section.startswith('<section id="eta-table-2">')), None)
    if eta_section:
        (reports / eta_review_name).write_text(_REVIEW_HTML + eta_section + "</html>\n", encoding="utf-8")
    seconds_per_page = (
        f"{parse_seconds / parsed_pages:.2f} s/page" if parsed_pages else "unavailable on cache-only runs"
    )
    (reports / f"{report_stem}.md").write_text(
        "\n".join(
            [
                "# Phase 2 — Local Docling sample",
                "",
                f"- Requested {sum(len(sample.pages) for sample in samples)} pages in {len(samples)} PDF ranges.",
                f"- Parsed {parsed_pages} pages. Reused {reused_pages} pages.",
                f"- Found {digital_tables} pdfplumber tables and {tables} Docling tables. "
                f"Docling fallbacks: {fallbacks}.",
                f"- Prepared {pieces} text pieces with heading paths where available. "
                f"OCR markers replaced: {cleaned_markers}.",
                f"- {device.upper()} model initialization {model_seconds:.2f} s. "
                f"Conversion {parse_seconds:.2f} s ({seconds_per_page}).",
                "- OCR enabled with Docling default regions and RapidOCR ONNX Runtime (`iso:de`).",
                "- Table structure recognition and cell matching enabled.",
                f"- [Compare the original pages and extracted tables]({review_name}).",
                *(
                    [f"- [ETA Annex 2 Table 2 on PDF page 34]({eta_review_name}). Pages 31–32 contain sleeve drawings."]
                    if eta_section
                    else []
                ),
                "",
                "| PDF | Pages | pdfplumber | Docling | Conversion time | "
                f"JSON in `index/{parsed.relative_to(output).as_posix()}/` |",
                "|---|---:|---:|---:|---:|---|",
                *details,
                "",
                "## Table disagreements needing review",
                "",
                "Both candidates are available in the comparison page. Selection waits for review.",
                "",
                *(f"- {item.replace('#LINK', review_name)}" for item in disagreements or ["None"]),
                "",
                "## Hardboard worksheets",
                "",
                "Recommendation cells are blank for manual entry. The worksheet rows use `read_by = manual`.",
                "",
                *manual,
                "",
                "## Remaining CJK glyphs from OCR",
                "",
                *(f"- {issue}" for issue in ocr_issues or ["None"]),
                "",
                "## Errors",
                "",
                *(f"- {error}" for error in errors or ["None"]),
                "",
                "The visual table check precedes the full Docling run on the compute node.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return not errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu", help="Docling inference device.")
    parser.add_argument("--only", nargs="+", metavar="PATH:PAGES", help="Override the named phase 2 sample ranges.")
    args = parser.parse_args()
    root = Path(get_path(CORPUS_ROOT_ELEMENT))
    output = Path(get_path("")).parent / "index"
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        samples = select_samples(output / "manifest.csv", args.only)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0 if run_sample(root, output, samples, args.device) else 1


if __name__ == "__main__":
    raise SystemExit(main())
