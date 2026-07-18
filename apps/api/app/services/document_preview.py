from pathlib import Path

import fitz
from docx import Document
from openpyxl import load_workbook

from app.contracts import DocumentPreviewLine, Evidence


CONTEXT_RADIUS = 6
MAX_PDF_LINES = 80
MAX_DOCUMENT_PARAGRAPHS = 250


def _decode_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "iso-8859-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _window(
    values: list[str],
    target_number: int | None,
    *,
    prefix: str,
    fallback: str,
) -> list[DocumentPreviewLine]:
    if not values:
        return [DocumentPreviewLine(label=prefix, content=fallback, highlighted=True)]

    target_index = (target_number - 1) if target_number else -1
    if target_index < 0 or target_index >= len(values):
        matching_index = next(
            (index for index, value in enumerate(values) if fallback.strip() in value),
            -1,
        )
        target_index = matching_index

    if target_index < 0:
        return [DocumentPreviewLine(label=prefix, content=fallback, highlighted=True)]

    start = max(0, target_index - CONTEXT_RADIUS)
    end = min(len(values), target_index + CONTEXT_RADIUS + 1)
    return [
        DocumentPreviewLine(
            label=str(index + 1),
            content=values[index],
            highlighted=index == target_index,
        )
        for index in range(start, end)
    ]


def _spreadsheet_lines(path: Path, evidence: Evidence) -> list[DocumentPreviewLine]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = (
            workbook[evidence.sheet]
            if evidence.sheet in workbook.sheetnames
            else workbook.worksheets[0]
        )
        target = evidence.row_number or 1
        start = max(1, target - CONTEXT_RADIUS)
        end = min(sheet.max_row, target + CONTEXT_RADIUS)
        lines = []
        for row_number, row in enumerate(
            sheet.iter_rows(min_row=start, max_row=end, values_only=True),
            start=start,
        ):
            content = "  |  ".join(
                "" if value is None else str(value) for value in row
            ).rstrip("  |")
            lines.append(
                DocumentPreviewLine(
                    label=str(row_number),
                    content=content,
                    highlighted=row_number == target,
                )
            )
        return lines or [
            DocumentPreviewLine(
                label=evidence.cell or str(target),
                content=evidence.passage,
                highlighted=True,
            )
        ]
    finally:
        workbook.close()


def _pdf_lines(path: Path, evidence: Evidence) -> tuple[list[DocumentPreviewLine], bool]:
    document = fitz.open(path)
    try:
        page_number = min(max((evidence.page or 1) - 1, 0), max(document.page_count - 1, 0))
        values = [
            line.strip()
            for line in document[page_number].get_text("text").splitlines()
            if line.strip()
        ]
        normalized_passage = " ".join(evidence.passage.split())
        target_index = next(
            (
                index
                for index, value in enumerate(values)
                if value in normalized_passage or normalized_passage in value
            ),
            -1,
        )
        if target_index < 0:
            return [
                DocumentPreviewLine(
                    label=f"p.{page_number + 1}",
                    content=evidence.passage,
                    highlighted=True,
                )
            ], len(values) > 0
        start = max(0, target_index - CONTEXT_RADIUS)
        end = min(len(values), target_index + CONTEXT_RADIUS + 1, start + MAX_PDF_LINES)
        return [
            DocumentPreviewLine(
                label=str(index + 1),
                content=values[index],
                highlighted=index == target_index,
            )
            for index in range(start, end)
        ], start > 0 or end < len(values)
    finally:
        document.close()


def _document_paragraphs(path: Path, evidence: Evidence) -> tuple[list[DocumentPreviewLine], bool]:
    paragraphs = [
        paragraph.text
        for paragraph in Document(path).paragraphs
        if paragraph.text.strip()
    ]
    target_index = (evidence.paragraph_number - 1) if evidence.paragraph_number else -1
    if target_index < 0 or target_index >= len(paragraphs):
        target_index = next(
            (
                index
                for index, paragraph in enumerate(paragraphs)
                if evidence.passage.strip() in paragraph
            ),
            -1,
        )
    if target_index < 0:
        return [
            DocumentPreviewLine(
                label="¶",
                content=evidence.passage,
                highlighted=True,
            )
        ], bool(paragraphs)

    if len(paragraphs) <= MAX_DOCUMENT_PARAGRAPHS:
        return [
            DocumentPreviewLine(
                label=str(index + 1),
                content=paragraph,
                highlighted=index == target_index,
            )
            for index, paragraph in enumerate(paragraphs)
        ], False
    return _window(
        paragraphs,
        target_index + 1,
        prefix="¶",
        fallback=evidence.passage,
    ), True


def build_document_preview(
    path: Path,
    evidence: Evidence,
) -> tuple[list[DocumentPreviewLine], bool]:
    source_type = evidence.source_type
    if source_type == "xlsx":
        return _spreadsheet_lines(path, evidence), True
    if source_type == "docx":
        return _document_paragraphs(path, evidence)
    if source_type == "pdf":
        return _pdf_lines(path, evidence)

    values = _decode_text(path).splitlines()
    return _window(
        values,
        evidence.line_number or evidence.row_number,
        prefix="1",
        fallback=evidence.passage,
    ), len(values) > CONTEXT_RADIUS * 2 + 1
