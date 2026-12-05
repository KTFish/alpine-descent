# SFS ingest licenses

The Python package versions below come from `uv.lock`. The table covers the tools used directly by ingest and the libraries that supply its PDF and model runtimes.

| Tool | Version | License | Role |
|---|---|---|---|
| Python / SQLite | 3.12.6 / 3.45.3 in the verified environment | PSF-2.0 / public domain | Runtime and single-file database |
| uv | 0.12.5 | MIT OR Apache-2.0 | Dependency resolution and execution |
| pypdf | 7.2.0 | BSD-3-Clause | PDF page counts and fast text inspection |
| pdfplumber | 0.11.11 | MIT | Digital PDF table extraction with template-specific geometry. [pdfplumber project](https://github.com/jsvine/pdfplumber) |
| fontTools | 4.69.1 | MIT | pypdf decoding support for CFF fonts in older PDFs |
| Lingua | 2.2.0 | Apache-2.0 | Page language detection with bundled statistical language models |
| Docling and Docling Slim | 2.156.0 | MIT | PDF conversion, OCR orchestration, and table extraction |
| Docling Core | 2.109.0 | MIT | Document representation and JSON export |
| Docling Parse | 7.28.0 | MIT | Docling's PDF text and geometry backend |
| Docling IBM Models | 4.0.5 | MIT | Code for the layout and table models |
| pypdfium2 | 5.15.2 | BSD-3-Clause, Apache-2.0 and bundled dependency licenses | PDF rendering |
| RapidOCR | 3.10.0 | Apache-2.0 | OCR model selection and recognition |
| ONNX Runtime | 1.32.0 | MIT | RapidOCR inference |
| PyTorch | 2.15.0 | BSD-3-Clause with bundled component licenses in the wheel | Docling model inference |
| TorchVision | 0.29.2 | BSD-3-Clause | Image operations for document models |
| python-docx | 1.2.0 | MIT | DOCX memo reading |
| openpyxl | 3.1.5 | MIT | XLSX reading |
| huggingface_hub | 2.6.0 | Apache-2.0 | Transitive Docling dependency for model distribution. The compute node opens prepared checkpoints offline. |
| python-dotenv | 1.2.4 | BSD-3-Clause | Local `.env` settings |
| Ruff, mypy and pytest | 0.17.6, 2.4.1 and 9.2.0 | MIT | Linting, formatting, type checking and testing |

| Model | Version or source revision | License | Role |
|---|---|---|---|
| Lingua language models | Bundled with Lingua 2.2.0 | Apache-2.0 | Classify operating-instruction pages. [Lingua project and license](https://github.com/pemistahl/lingua-py) |
| Docling Layout Heron | `main` in Docling 2.156.0's default model spec | Apache-2.0 | Detect layout regions. [Heron model card](https://huggingface.co/docling-project/docling-layout-heron) |
| TableFormer | `v2.3.0` of `docling-project/docling-models` | CDLA-Permissive-2.0 | Recognize rows, columns and spanning cells. [TableFormer release and license](https://huggingface.co/docling-project/docling-models/blob/v2.3.0/README.md) |
| PaddleOCR weights selected by RapidOCR | PP-OCRv6 small detection and German recognition, plus the PP-OCRv4 angle classifier | Apache-2.0 | OCR for image regions. [RapidOCR model licenses](https://github.com/RapidAI/RapidOCR/blob/main/python/MODEL_LICENSES.md) |

The model entries describe the configured Phase 2 stack. The Phase 0 OCR check validates its options and language resolution without downloading model weights.
