import io

from docx import Document

from services.document_text_extractor import extract_document_text


def test_extract_docx_reads_paragraphs_and_tables():
    document = Document()
    document.add_paragraph("제품명을 한 번 이상 언급하세요.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "금지"
    table.cell(0, 1).text = "경쟁사 로고 노출"
    buffer = io.BytesIO()
    document.save(buffer)

    result = extract_document_text("guide.docx", buffer.getvalue())

    # DOCX is converted to a paginated PDF so source_page is never empty.
    assert result.document_type == "pdf"
    assert result.page_count and result.page_count >= 1
    assert "[PAGE 1]" in result.text
    assert "제품명을 한 번 이상 언급하세요." in result.text
    assert "금지 | 경쟁사 로고 노출" in result.text
