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
