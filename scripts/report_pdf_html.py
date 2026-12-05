"""Render technical_report.md to print HTML (open in a browser, print to PDF, A4).

usage: python scripts/report_pdf_html.py technical_report.md report.html   (needs: pip install markdown)
"""
import sys
import markdown

src, out = sys.argv[1], sys.argv[2]
from pathlib import Path
repo = Path(__file__).resolve().parents[1].as_uri() + '/'
md = open(src, encoding='utf-8').read().replace('](figures/', '](' + repo + 'figures/')
body = markdown.markdown(md, extensions=['tables', 'fenced_code'])
css = """
@page { size: A4; margin: 13mm 14mm 13mm 14mm; }
body { font-family: 'Segoe UI', Helvetica, Arial, sans-serif; font-size: 9.3pt; line-height: 1.38; color: #1f2328; max-width: 180mm; margin: 0 auto; }
h1 { font-size: 19pt; margin: 0 0 4pt; border-bottom: 1px solid #d0d7de; padding-bottom: 4pt; }
h2:nth-of-type(2) { break-before: page; }
h2 { font-size: 13.5pt; margin: 13pt 0 5pt; border-bottom: 1px solid #d0d7de; padding-bottom: 2pt; break-after: avoid; }
p { margin: 0 0 6pt; } ul { margin: 0 0 6pt; padding-left: 16pt; } li { margin: 1pt 0; }
img { width: 100%; margin: 4pt 0; break-inside: avoid; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 8pt; font-size: 8.4pt; break-inside: auto; }
th, td { border: 1px solid #d0d7de; padding: 2.5pt 5pt; vertical-align: top; text-align: left; }
th { background: #f6f8fa; } tr { break-inside: avoid; }
code { font-family: Consolas, monospace; font-size: 8.4pt; background: #f6f8fa; padding: 0 2pt; border-radius: 3px; }
pre { background: #f6f8fa; padding: 6pt 8pt; border-radius: 4px; font-size: 8.2pt; white-space: pre-wrap; break-inside: avoid; }
pre code { padding: 0; }
"""
open(out, 'w', encoding='utf-8').write(f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>Technical report</title><style>{css}</style></head><body>{body}</body></html>')
print('ok')
