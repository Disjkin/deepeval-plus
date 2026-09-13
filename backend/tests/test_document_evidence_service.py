import asyncio
from datetime import date
from io import BytesIO

from app.domain.models import CaseAttachment, CaseSnapshot, Category
from app.services.document_evidence_service import DocumentEvidenceService


def test_docx_attachment_is_converted_to_document_evidence(tmp_path):
    from docx import Document

    document = Document()
    document.add_paragraph("合同金额为 100 元。")
    stream = BytesIO()
    document.save(stream)
    path = tmp_path / "合同.docx"
    path.write_bytes(stream.getvalue())
    case = CaseSnapshot(
        dataset_id="d",
        source_sheet="样本",
        source_row=2,
        original_case_id="doc1",
        category=Category.DOCUMENT_UNDERSTANDING,
        query="合同金额是多少",
        answer="合同金额为 100 元",
        evaluation_as_of=date.today(),
        attachments=[
            CaseAttachment(
                filename="合同.docx",
                extension=".docx",
                content_hash="hash",
                size_bytes=path.stat().st_size,
                storage_path=str(path),
                source_sheet="样本",
                source_row=2,
                source_column=5,
                anchor_cell="E2",
            )
        ],
        content_hash="h",
    )
    service = DocumentEvidenceService(ocr_base_url="https://ocr.test", ocr_api_key=None)

    evidence, unresolved, remote = asyncio.run(service.collect(run_id="r", case=case))

    assert unresolved == []
    assert evidence[0].source_type == "document"
    assert evidence[0].title.startswith("合同.docx")
    assert "100 元" in evidence[0].excerpt
    assert remote["parsed_files"][0]["status"] == "success"
