import csv
import io

from services.guideline_json import GUIDELINE_JSON_KEYS


def create_campaign(client):
    response = client.post(
        "/campaigns",
        json={
            "name": "여름 캠페인",
            "brand_name": "테스트 브랜드",
            "product_name": "선크림",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_guideline_source_is_saved_per_campaign(client):
    campaign_id = create_campaign(client)

    empty_source = client.get(f"/campaigns/{campaign_id}/guideline-source")
    assert empty_source.status_code == 200
    assert empty_source.json()["raw_guideline_text"] == ""

    raw_text = "제품명을 언급해야 한다.\n타 브랜드 제품이 노출되면 안 된다."
    saved_source = client.put(
        f"/campaigns/{campaign_id}/guideline-source",
        json={"raw_guideline_text": raw_text},
    )
    assert saved_source.status_code == 200
    assert saved_source.json()["raw_guideline_text"] == raw_text

    reloaded_source = client.get(f"/campaigns/{campaign_id}/guideline-source")
    assert reloaded_source.status_code == 200
    assert reloaded_source.json()["raw_guideline_text"] == raw_text


def test_normalize_updates_saved_guideline_source(client):
    campaign_id = create_campaign(client)
    raw_text = "제품 패키지가 노출되어야 한다.\n경쟁사 제품이 나오면 안 된다."

    normalized = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": raw_text},
    )
    assert normalized.status_code == 201

    source = client.get(f"/campaigns/{campaign_id}/guideline-source")
    assert source.status_code == 200
    assert source.json()["raw_guideline_text"] == raw_text


def test_normalized_guidelines_csv_contains_latest_saved_values(client):
    campaign_id = create_campaign(client)
    normalized = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "제품명을 언급해야 한다."},
    )
    item = normalized.json()[0]
    updated_requirement = "영상에서 선크림을 두 번 언급해야 한다."
    update_response = client.put(
        f"/guideline-items/{item['id']}",
        json={
            **{
                key: item[key]
                for key in (
                    "source_page",
                    "guideline_type",
                    "original_clause",
                    "group",
                    "detection_method",
                    "pass_condition",
                    "fail_condition",
                    "critical_flag",
                    "score_weight",
                )
            },
            "requirement_text": updated_requirement,
        },
    )
    assert update_response.status_code == 200

    response = client.get(f"/campaigns/{campaign_id}/guidelines.csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "campaign_" in response.headers["content-disposition"]
    decoded = response.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(decoded)))
    assert len(rows) == 1
    assert rows[0]["requirement_text"] == updated_requirement
    assert rows[0]["critical_flag"] == "false"


def test_normalized_guidelines_json_contains_prompt_schema_and_latest_edits(client):
    campaign_id = create_campaign(client)
    normalized = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "제품명을 언급해야 한다."},
    )
    item = normalized.json()[0]
    update_response = client.put(
        f"/guideline-items/{item['id']}",
        json={
            **{
                key: item[key]
                for key in (
                    "source_page",
                    "guideline_type",
                    "original_clause",
                    "requirement_text",
                    "group",
                    "detection_method",
                    "pass_condition",
                    "fail_condition",
                    "critical_flag",
                    "score_weight",
                )
            },
            "alternative_group_id": "ALT_001",
            "applicable_product": "product1",
            "need_human_check": True,
        },
    )
    assert update_response.status_code == 200

    response = client.get(f"/campaigns/{campaign_id}/guidelines.json")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-disposition"].endswith(
        f'"campaign_{campaign_id}_normalized_guidelines.json"'
    )
    rows = response.json()
    assert list(rows[0]) == GUIDELINE_JSON_KEYS
    assert rows[0]["alternative_group_id"] == "ALT_001"
    assert rows[0]["applicable_product"] == "product1"
    assert rows[0]["need_human_check"] is True
    assert rows[0]["is_approved"] == ""
    assert rows[0]["pass_condition"] == item["pass_condition"]
    assert rows[0]["fail_condition"] == item["fail_condition"]


def test_normalization_error_creates_editable_fallback_items(client, monkeypatch):
    from routers import guidelines
    from services.clova_guideline_normalizer import ClovaNormalizationError

    campaign_id = create_campaign(client)

    def fail_normalization(*_args):
        raise ClovaNormalizationError("모델 응답 검증 실패", 502)

    monkeypatch.setattr(guidelines, "normalize_with_clova", fail_normalization)
    response = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={
            "raw_guideline_text": (
                "제품명을 영상에서 언급해야 한다.\n"
                "타 브랜드 제품이 노출되면 안 된다."
            )
        },
    )

    assert response.status_code == 201
    assert len(response.json()) == 2
    assert response.json()[0]["original_clause"] == "제품명을 영상에서 언급해야 한다."
    assert client.get(f"/campaigns/{campaign_id}/guidelines").json() == response.json()


def test_delete_campaign_removes_related_records_and_uploaded_file(client):
    campaign_id = create_campaign(client)
    client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "제품명을 언급해야 한다."},
    )
    upload = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("sample.mp4", b"video-data", "video/mp4")},
    )
    assert upload.status_code == 201

    from pathlib import Path

    uploaded_path = Path(upload.json()["file_path"])
    assert uploaded_path.exists()

    deleted = client.delete(f"/campaigns/{campaign_id}")
    assert deleted.status_code == 204
    assert not uploaded_path.exists()
    assert client.get(f"/campaigns/{campaign_id}").status_code == 404
    assert client.get(f"/campaigns/{campaign_id}/guidelines").status_code == 404


def test_document_normalization_saves_text_and_items(client, monkeypatch):
    from routers import guidelines
    from services.document_text_extractor import ExtractedDocument

    campaign_id = create_campaign(client)
    extracted_text = "제품명을 언급해야 한다.\n경쟁사 제품은 노출하면 안 된다."
    monkeypatch.setattr(
        guidelines,
        "extract_document_text",
        lambda filename, _file_bytes: ExtractedDocument(
            filename=filename,
            document_type="docx",
            text=extracted_text,
            page_count=None,
        ),
    )
    monkeypatch.setattr(
        guidelines,
        "normalize_with_clova",
        lambda _text, _filename: [
            {
                "item_id": "1",
                "source_page": "",
                "guideline_type": "do",
                "original_clause": "제품명을 언급해야 한다.",
                "requirement_text": "영상 내 제품명을 1회 이상 언급해야 함",
                "detection_method": "asr",
                "group": "required_mention",
                "pass_condition": "제품명이 음성으로 1회 이상 언급됨",
                "fail_condition": "제품명이 음성으로 언급되지 않음",
                "critical_flag": False,
                "score_weight": 1.0,
            }
        ],
    )

    response = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize-document",
        files={
            "file": (
                "guide.docx",
                b"PK-test",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 201
    assert response.json()["item_count"] == 1
    assert response.json()["items"][0]["original_clause"] == "제품명을 언급해야 한다."

    source = client.get(f"/campaigns/{campaign_id}/guideline-source")
    assert source.json()["raw_guideline_text"] == extracted_text


def test_document_normalization_returns_warning_with_fallback_items(client, monkeypatch):
    from routers import guidelines
    from services.clova_guideline_normalizer import ClovaNormalizationError
    from services.document_text_extractor import ExtractedDocument

    campaign_id = create_campaign(client)
    monkeypatch.setattr(
        guidelines,
        "extract_document_text",
        lambda filename, _file_bytes: ExtractedDocument(
            filename=filename,
            document_type="docx",
            text="제품명을 영상에서 언급해야 한다.",
            page_count=None,
        ),
    )

    def fail_normalization(*_args):
        raise ClovaNormalizationError("잘못된 CSV", 502)

    monkeypatch.setattr(guidelines, "normalize_with_clova", fail_normalization)
    response = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize-document",
        files={
            "file": (
                "guide.docx",
                b"PK-test",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 201
    assert response.json()["item_count"] == 1
    assert "수정 가능한 임시 항목" in response.json()["warning"]


def test_video_history_includes_saved_evaluation(client):
    campaign_id = create_campaign(client)
    normalized = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "제품명을 언급해야 한다."},
    )
    assert normalized.status_code == 201
    upload = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("history.mp4", b"video-data", "video/mp4")},
        data={"transcript_text": "선크림을 소개합니다."},
    )
    assert upload.status_code == 201
    video_id = upload.json()["id"]
    assert client.post(f"/videos/{video_id}/analyze").status_code == 200

    history = client.get(f"/campaigns/{campaign_id}/video-history")
    assert history.status_code == 200
    assert history.json()[0]["id"] == video_id
    assert history.json()[0]["analyzed"] is True
    assert history.json()[0]["score"] is not None
