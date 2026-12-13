"""Check the locked Docling OCR configuration without loading any documents or weights."""

from pathlib import Path

from docling.datamodel.pipeline_options import OcrMode, RapidOcrOptions, TableStructureOptions
from src.ingest.docling_job import pdf_options


def test_pdf_ocr_configuration_is_available() -> None:
    options = pdf_options()
    ocr = options.ocr_options

    assert options.do_ocr
    assert type(options.ocr_options) is RapidOcrOptions
    assert isinstance(ocr, RapidOcrOptions)
    assert ocr.mode is OcrMode.DEFAULT
    assert ocr.backend == "onnxruntime"
    assert ocr.lang == ["iso:de-Latn"]
    assert options.do_table_structure
    assert isinstance(options.table_structure_options, TableStructureOptions)
    assert options.table_structure_options.do_cell_matching


def test_node_options_use_cuda_and_local_checkpoints(tmp_path: Path) -> None:
    options = pdf_options("cuda", tmp_path)

    assert options.accelerator_options.device == "cuda"
    assert options.artifacts_path == tmp_path
    assert isinstance(options.ocr_options, RapidOcrOptions)
    assert options.ocr_options.mode is OcrMode.DEFAULT
    assert options.ocr_options.backend == "onnxruntime"
