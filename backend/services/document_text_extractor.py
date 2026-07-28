import io
import re
from dataclasses import dataclass
from xml.sax.saxutils import escape


MAX_PDF_PAGES = 100
# Adobe CJK font bundled with reportlab, so no external font file is required.
DOCX_PDF_FONT = "HYSMyeongJo-Medium"
_cid_font_registered = False


class DocumentExtractionError(Exception):
    def __init__(self, detail: str, status_code: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class ExtractedDocument:
    filename: str
    document_type: str
    text: str
    page_count: int | None
    warning: str | None = None


def _clean_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_pdf(filename: str, file_bytes: bytes) -> ExtractedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise DocumentExtractionError(
            "PDF 처리 모듈이 설치되지 않았습니다. backend requirements를 다시 설치해 주세요.",
            status_code=503,
        ) from exc

    try:
        reader = PdfReader(io.BytesIO(file_bytes), strict=False)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise DocumentExtractionError("암호화된 PDF는 처리할 수 없습니다.") from exc
        page_count = len(reader.pages)
        if page_count == 0:
            raise DocumentExtractionError("페이지가 없는 PDF입니다.")
        if page_count > MAX_PDF_PAGES:
            raise DocumentExtractionError(f"PDF는 최대 {MAX_PDF_PAGES}페이지까지 처리할 수 있습니다.")

        sections: list[str] = []
        empty_pages: list[int] = []
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = _clean_text(page.extract_text() or "")
            if page_text:
                sections.append(f"[PAGE {page_number}]\n{page_text}")
            else:
                empty_pages.append(page_number)
        extracted = "\n\n".join(sections).strip()
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError("PDF 파일을 읽지 못했습니다. 손상되었거나 지원되지 않는 파일입니다.") from exc

    if not extracted:
        raise DocumentExtractionError(
            "이 PDF에는 추출 가능한 텍스트가 없습니다. OCR은 사용하지 않으므로 텍스트가 포함된 PDF 또는 DOCX를 올려 주세요."
        )

    warning = None
    if empty_pages:
        page_label = ", ".join(map(str, empty_pages[:8]))
        if len(empty_pages) > 8:
            page_label += " 외"
        warning = f"{page_label}페이지는 이미지이거나 텍스트가 없어 분석에서 제외되었습니다."
    return ExtractedDocument(filename, "pdf", extracted, page_count, warning)


def _table_text(table) -> str:
    rows: list[str] = []
    for row in table.rows:
        cells = [_clean_text(cell.text) for cell in row.cells]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _docx_blocks(file_bytes: bytes) -> list[str]:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise DocumentExtractionError(
            "DOCX 처리 모듈이 설치되지 않았습니다. backend requirements를 다시 설치해 주세요.",
            status_code=503,
        ) from exc

    try:
        document = Document(io.BytesIO(file_bytes))
        blocks: list[str] = []
        for block in document.iter_inner_content():
            if isinstance(block, Paragraph):
                text = _clean_text(block.text)
            elif isinstance(block, Table):
                text = _table_text(block)
            else:
                text = ""
            if text:
                blocks.append(text)

        header_footer_text: list[str] = []
        for section in document.sections:
            for container in (section.header, section.footer):
                for paragraph in container.paragraphs:
                    text = _clean_text(paragraph.text)
                    if text and text not in header_footer_text:
                        header_footer_text.append(text)
        if header_footer_text:
            blocks.append("[HEADER/FOOTER]\n" + "\n".join(header_footer_text))
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError("DOCX 파일을 읽지 못했습니다. 손상되었거나 지원되지 않는 파일입니다.") from exc

    return blocks


def _render_text_blocks_to_pdf(blocks: list[str]) -> bytes:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError as exc:
        raise DocumentExtractionError(
            "DOCX를 PDF로 변환하는 모듈(reportlab)이 설치되지 않았습니다. "
            "backend requirements를 다시 설치해 주세요.",
            status_code=503,
        ) from exc

    global _cid_font_registered
    if not _cid_font_registered:
        pdfmetrics.registerFont(UnicodeCIDFont(DOCX_PDF_FONT))
        _cid_font_registered = True

    style = ParagraphStyle("guideline", fontName=DOCX_PDF_FONT, fontSize=11, leading=16)
    flowables = []
    for block in blocks:
        for line in block.splitlines():
            text = line.strip()
            if text:
                flowables.append(Paragraph(escape(text), style))
        flowables.append(Spacer(1, 6))
    if not flowables:
        raise DocumentExtractionError("DOCX에서 분석할 텍스트를 찾지 못했습니다.")

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    ).build(flowables)
    return buffer.getvalue()


def _extract_docx(filename: str, file_bytes: bytes) -> ExtractedDocument:
    blocks = _docx_blocks(file_bytes)
    if not blocks:
        raise DocumentExtractionError("DOCX에서 분석할 텍스트를 찾지 못했습니다.")

    # DOCX has no fixed pagination, so source_page would be empty. Convert to a
    # paginated PDF and reuse the PDF path so every item gets a real [PAGE n].
    pdf_bytes = _render_text_blocks_to_pdf(blocks)
    converted = _extract_pdf(filename, pdf_bytes)

    warning = "DOCX를 PDF로 변환해 페이지(source_page)를 부여했습니다."
    if converted.warning:
        warning = f"{warning} {converted.warning}"
    return ExtractedDocument(
        filename=filename,
        document_type=converted.document_type,
        text=converted.text,
        page_count=converted.page_count,
        warning=warning,
    )


def extract_document_text(filename: str, file_bytes: bytes) -> ExtractedDocument:
    lowered = filename.lower()
    if lowered.endswith(".pdf"):
        if not file_bytes.startswith(b"%PDF"):
            raise DocumentExtractionError("올바른 PDF 파일이 아닙니다.")
        return _extract_pdf(filename, file_bytes)
    if lowered.endswith(".docx"):
        if not file_bytes.startswith(b"PK"):
            raise DocumentExtractionError("올바른 DOCX 파일이 아닙니다.")
        return _extract_docx(filename, file_bytes)
    raise DocumentExtractionError("PDF 또는 DOCX 파일만 업로드할 수 있습니다.")
