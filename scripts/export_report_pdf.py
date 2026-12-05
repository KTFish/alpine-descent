"""Export technical_report.md to AlpineDescent_Report.pdf via headless Chrome."""

import argparse
import base64
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import markdown

REPO_ROOT = Path(__file__).resolve().parent.parent

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
]


def find_chrome(explicit: str | None = None) -> str:
    """Return path to a Chrome/Chromium binary."""
    if explicit:
        return explicit
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    raise FileNotFoundError(
        "Could not find Chrome or Chromium. Pass --chrome or install google-chrome."
    )


def inline_images(html: str, base_dir: Path) -> str:
    """Embed local image references as base64 data URIs."""

    def repl(match: re.Match) -> str:
        src = match.group(1)
        img_path = (base_dir / src).resolve()
        if not img_path.exists():
            return match.group(0)
        mime, _ = mimetypes.guess_type(str(img_path))
        b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
        return f'src="data:{mime or "image/png"};base64,{b64}"'

    return re.sub(r'src="([^"]+)"', repl, html)


def build_html(md_path: Path) -> str:
    """Convert Markdown to styled print HTML."""
    md_text = md_path.read_text(encoding="utf-8")
    body_html = markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "sane_lists"],
    )
    body_html = inline_images(body_html, md_path.parent)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Technical report: SFS flat-roof fastening assistant</title>
<style>
  @page {{
    size: A4;
    margin: 12mm 13mm 13mm 13mm;
    @bottom-right {{
      content: counter(page) " / " counter(pages);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 7.5pt;
      color: #666;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    font-size: 8.6pt;
    line-height: 1.34;
    color: #1a1a1a;
    margin: 0;
  }}
  h1 {{
    font-size: 14.5pt;
    line-height: 1.2;
    margin: 0 0 5pt 0;
    border-bottom: 1.5pt solid #222;
    padding-bottom: 3pt;
  }}
  h2 {{
    font-size: 10.5pt;
    margin: 9pt 0 4pt 0;
    color: #111;
    border-bottom: 0.5pt solid #ccc;
    padding-bottom: 1.5pt;
    break-after: avoid;
  }}
  p {{
    margin: 0 0 4.5pt 0;
  }}
  ul, ol {{
    margin: 0 0 4.5pt 0;
    padding-left: 15pt;
  }}
  li {{
    margin-bottom: 2pt;
  }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 7.8pt;
    background: #f4f4f6;
    padding: 0.5pt 2.5pt;
    border-radius: 2pt;
  }}
  pre {{
    background: #f4f4f6;
    border: 0.5pt solid #ddd;
    border-radius: 3pt;
    padding: 4.5pt 7pt;
    margin: 4pt 0 5.5pt 0;
    font-size: 7.6pt;
    line-height: 1.3;
    white-space: pre-wrap;
    break-inside: avoid;
  }}
  pre code {{
    background: none;
    padding: 0;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 4.5pt 0 6pt 0;
    font-size: 7.8pt;
    line-height: 1.26;
  }}
  th, td {{
    border: 0.5pt solid #ccc;
    padding: 3pt 4.5pt;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: #f0f2f5;
    font-weight: 600;
  }}
  tr {{
    break-inside: avoid;
  }}
  img {{
    display: block;
    max-width: 100%;
    max-height: 62mm;
    width: auto;
    height: auto;
    margin: 4pt auto 6pt auto;
    break-inside: avoid;
  }}
  a {{
    color: #1a56db;
    text-decoration: none;
  }}
</style>
</head>
<body>
{body_html}
</body>
</html>
"""


def check_page_count(pdf_path: Path, max_pages: int | None) -> int:
    """Return PDF page count and optionally enforce max_pages."""
    import fitz

    doc = fitz.open(pdf_path)
    pages = len(doc)
    doc.close()
    if max_pages is not None and pages > max_pages:
        raise SystemExit(
            f"Error: {pdf_path.name} has {pages} pages (limit: {max_pages})."
        )
    return pages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=REPO_ROOT / "technical_report.md",
        help="Input Markdown file.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "AlpineDescent_Report.pdf",
        help="Output PDF file.",
    )
    parser.add_argument(
        "--chrome",
        default=None,
        help="Explicit path to Chrome/Chromium binary.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=6,
        help="Fail if the generated PDF exceeds this many pages (0 to disable).",
    )
    args = parser.parse_args()

    chrome = find_chrome(args.chrome)
    html = build_html(args.input.resolve())
    output_pdf = args.output.resolve()

    with tempfile.TemporaryDirectory() as tmpdir:
        html_path = Path(tmpdir) / "report.html"
        html_path.write_text(html, encoding="utf-8")
        cmd = [
            chrome,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={output_pdf}",
            html_path.as_uri(),
        ]
        subprocess.run(cmd, check=True)

    max_pages = args.max_pages if args.max_pages > 0 else None
    pages = check_page_count(output_pdf, max_pages)
    print(f"Wrote {output_pdf} ({pages} pages)")


if __name__ == "__main__":
    main()
