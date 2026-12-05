"""Source-backed metadata for the phase 1 manifest."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

DOC_TYPES = {
    "Catalogues": "catalogue",
    "DoPs": "dop",
    "EPDs": "epd",
    "ETA": "eta",
    "FM CoC documents": "fm_certificate",
    "FR Images": "image",
    "FR Infos": "fr_info",
    "Hardboard recommendations": "hardboard",
    "International contact sheet": "contact_sheet",
    "Operating instructions": "operating_instructions",
    "Partial safety factors Ym": "design_rules",
    "Product Sheets": "product_sheet",
    "Roof Calculator FM calculations": "roof_calculator",
    "Warranties": "warranty",
    "isoweld Pull-through Values": "sheet",
}

_FILE_DATE = re.compile(r"(?<!\d)(20\d{2}|19\d{2})[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])(?!\d)")
_DOP_DATE = re.compile(r"Heerbrugg\s*,\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", re.IGNORECASE)
_LANGUAGE = re.compile(r"(?:^|[_ -])(DE|EN|FR|IT)(?=$|[_ -])", re.IGNORECASE)
_VERSION = re.compile(r"(?:^|[_ -])v(\d+(?:\.\d+)*)(?=$|[_ -])", re.IGNORECASE)


class PlanMismatch(ValueError):
    """The corpus needs a decision the keep rules do not provide."""


@dataclass(frozen=True)
class Warranty:
    years: int
    edition: str
    family: str
    product: str | None

    @property
    def template_id(self) -> str:
        scope = "_welding" if self.family == "welding" else ""
        return f"WD-{self.years}{scope}_{self.edition}"


_WARRANTY = re.compile(
    r"WD-(?P<years>10|15|20)_(?:dt-en_1025_(?P<family>Fastener|Sleeve|Stress_plate)_(?P<current>.+)"
    r"|(?P<older>.+)_dt-en_?04-2022|(?P<welding>Welding)_dt-en_1225)",
    re.IGNORECASE,
)
_FAMILIES = {
    "Fasteners": "fastener",
    "Sleeves": "sleeve",
    "Stress Plates": "stress_plate",
    "Weld Warranties": "welding",
}


def warranty_metadata(path: PurePosixPath) -> Warranty:
    match = _WARRANTY.fullmatch(path.stem)
    family = _FAMILIES.get(path.parent.name)
    if match is None or family is None or path.parts[1] != f"{match['years']} Years":
        raise PlanMismatch(f"Warranty name and folders do not identify its template: {path}")
    if match["family"] and match["family"].lower() != family or bool(match["welding"]) != (family == "welding"):
        raise PlanMismatch(f"Warranty name and folder disagree on family: {path}")
    edition = "2025-12" if match["welding"] else "2025-10" if match["current"] else "2022-04"
    return Warranty(int(match["years"]), edition, family, match["current"] or match["older"])


@dataclass(frozen=True)
class Metadata:
    doc_type: str
    title: str
    language: str | None
    doc_date: str | None
    date_source: str
    version: str | None
    product_codes: list[str]

    @property
    def notes(self) -> dict[str, str]:
        fields = {
            "language": self.language,
            "doc_date": self.doc_date,
            "version": self.version,
            "product_codes": self.product_codes,
        }
        return {field: "not stated unambiguously in manifest sources" for field, value in fields.items() if not value}


def _valid_date(year: str, month: str, day: str) -> str | None:
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def document_metadata(
    path: PurePosixPath,
    *,
    signed_dates: list[str],
    footer: str,
    warranty: Warranty | None,
) -> Metadata:
    group = path.parts[0]
    doc_type = DOC_TYPES.get(group, "other")
    if path.suffix.lower() == ".srt":
        doc_type = "transcript"
    elif path.suffix.lower() == ".xlsx":
        doc_type = "sheet"
    title = path.stem
    product_codes: list[str] = []
    language: str | None = None
    if warranty is not None:
        language = "DE,EN"
        if warranty.product:
            product_codes.append(warranty.product)
    elif doc_type == "catalogue" and path.parent.name in {"DE", "EN", "FR", "IT"}:
        language = path.parent.name
    elif doc_type in {"product_sheet", "hardboard", "epd"}:
        match = _LANGUAGE.search(path.stem)
        language = match[1].upper() if match else None
    if doc_type == "dop":
        parts = re.split(r"_Declaration of Performance\b", title, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) > 1 and parts[0]:
            product_codes.append(parts[0])
        language = "EN,DE,FR,IT"
    elif doc_type == "product_sheet":
        product = re.match(r"(.+?)[ _]+Product Sheet(?:[ _]|$)", title, re.IGNORECASE)
        if product and re.search(r"\d", product[1]):
            product_codes.append(product[1])
    version = _VERSION.search(title)
    candidates = [(title, "filename"), (footer, "docx_footer")]
    if doc_type == "fr_info" and len(path.parts) > 3:
        candidates.insert(1, (path.parts[2], "folder"))
    doc_date = None
    date_source = "none"
    for source, label in candidates:
        dates = {value for m in _FILE_DATE.finditer(source) if (value := _valid_date(*m.groups()))}
        if label == "docx_footer":
            dates.update(
                value
                for m in re.finditer(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", source)
                if (value := _valid_date(m[3], m[2], m[1]))
            )
        if len(dates) == 1:
            doc_date, date_source = dates.pop(), label
            break
        if len(dates) > 1:
            break
    else:
        if len(signed_dates) == 1:
            doc_date, date_source = signed_dates[0], "signed_pdf_text"
        elif warranty is not None:
            doc_date, date_source = warranty.edition, "filename"
    return Metadata(doc_type, title, language, doc_date, date_source, version[1] if version else None, product_codes)


def signed_dop_dates(text: str) -> set[str]:
    return {value for match in _DOP_DATE.finditer(text) if (value := _valid_date(match[3], match[2], match[1]))}
