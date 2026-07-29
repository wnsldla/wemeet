import csv
import io
import json

from sqlalchemy import create_engine, inspect, text

from services.guideline_json import GUIDELINE_JSON_KEYS


def create_campaign(client):
    response = client.post(
        "/campaigns",
        json={
            "name": "여름 캠페인",
            "brand_name": "테스트 브랜드",
            "product_names": ["선크림"],
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_campaign_optional_evaluation_metadata_can_be_saved_and_updated(client):
    created = client.post(
        "/campaigns",
        json={
            "name": "시장 방문 캠페인",
            "brand_name": "테스트 브랜드",
            "product_names": ["바디워시"],
        },
    )

    assert created.status_code == 201
    campaign = created.json()

    updated = client.put(
        f"/campaigns/{campaign['id']}",
        json={
            "name": campaign["name"],
            "brand_name": campaign["brand_name"],
            "product_names": campaign["product_names"],
        },
    )

    assert updated.status_code == 200


def test_campaign_supports_multiple_product_names(client):
    created = client.post(
        "/campaigns",
        json={
            "name": "멀티 제품 캠페인",
            "brand_name": "테스트 브랜드",
            "product_names": ["Orange Carrot Serum", "Orange Carrot Cream", "선세럼"],
        },
    )

    assert created.status_code == 201
    assert created.json()["product_names"] == [
        "Orange Carrot Serum",
        "Orange Carrot Cream",
        "선세럼",
    ]

    rejected = client.post(
        "/campaigns",
        json={
            "name": "너무 많은 제품",
            "brand_name": "테스트 브랜드",
            "product_names": ["A", "B", "C", "D"],
        },
    )

    assert rejected.status_code == 422


def test_legacy_product_name_is_backfilled_to_product_names(tmp_path, monkeypatch):
    import database

    legacy_engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    with legacy_engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE campaigns ("
                "id INTEGER PRIMARY KEY, "
                "name VARCHAR(200), "
                "brand_name VARCHAR(200), "
                "product_name VARCHAR(200)"
                ")"
            )
        )
        connection.execute(
            text(
                "INSERT INTO campaigns (id, name, brand_name, product_name) "
                "VALUES (1, 'Legacy', 'Brand', 'Serum / Cream and Mist')"
            )
        )

    monkeypatch.setattr(database, "engine", legacy_engine)
    database._migrate_campaign_products()

    columns = {column["name"] for column in inspect(legacy_engine).get_columns("campaigns")}
    assert "product_name" not in columns
    assert "product_names" in columns
    with legacy_engine.connect() as connection:
        product_names = connection.execute(
            text("SELECT product_names FROM campaigns WHERE id = 1")
        ).scalar_one()
    assert json.loads(product_names) == ["Serum", "Cream", "Mist"]
    legacy_engine.dispose()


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


def test_hashtag_and_account_guidelines_are_excluded(client):
    campaign_id = create_campaign(client)
    normalized = client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={
            "raw_guideline_text": (
                "제품명을 영상에서 언급해야 한다.\n"
                "캡션에 #브랜드 해시태그를 포함해야 한다.\n"
                "브랜드 공식 계정을 태그해야 한다.\n"
                "@브랜드 멘션을 추가해야 한다.\n"
                "타 브랜드 제품이 노출되면 안 된다."
            )
        },
    )
    assert normalized.status_code == 201
    items = normalized.json()

    # Hashtag(#, 해시태그), account(계정), mention(@) guidelines are dropped.
    assert len(items) == 2
    clauses = [item["original_clause"] for item in items]
    assert clauses == [
        "제품명을 영상에서 언급해야 한다.",
        "타 브랜드 제품이 노출되면 안 된다.",
    ]
    for keyword in ("해시태그", "계정", "#", "@"):
        assert all(keyword not in clause for clause in clauses)

    # Remaining items are renumbered sequentially.
    assert [item["item_id"] for item in items] == ["ITEM_001", "ITEM_002"]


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
                    "pass_condition",
                    "fail_condition",
                    "critical_flag",
                    "score_weight",
                )
            },
            "applicable_product": "product1",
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
    assert rows[0]["applicable_product"] == "product1"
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


def test_export_videos_csv(client, monkeypatch):
    monkeypatch.setenv("VIDEO_EVALUATION_PROVIDER", "rule_based")
    campaign_id = create_campaign(client)  # brand_name "테스트 브랜드", product "선크림"
    client.post(
        f"/campaigns/{campaign_id}/guidelines/normalize",
        json={"raw_guideline_text": "제품명을 언급해야 한다."},
    )
    analyzed = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("analyzed.mp4", b"video", "video/mp4")},
        data={"transcript_text": "선크림을 사용했습니다."},
    )
    analyzed_id = analyzed.json()["id"]
    assert client.post(f"/videos/{analyzed_id}/analyze").status_code == 200

    pending = client.post(
        f"/campaigns/{campaign_id}/videos",
        files={"file": ("pending.mp4", b"video", "video/mp4")},
    )
    pending_id = pending.json()["id"]

    response = client.get("/exports/videos.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].endswith('"videos_export.csv"')

    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0] == [
        "캠페인아이디",
        "브랜드명",
        "영상아이디",
        "영상파일이름",
        "점수",
        "통과여부",
    ]
    by_video_id = {row[2]: row for row in rows[1:]}

    analyzed_row = by_video_id[str(analyzed_id)]
    assert analyzed_row[0] == str(campaign_id)
    assert analyzed_row[1] == "테스트 브랜드"
    assert analyzed_row[3] == "analyzed.mp4"
    assert analyzed_row[4] == "100"
    assert analyzed_row[5] == "통과"

    pending_row = by_video_id[str(pending_id)]
    assert pending_row[4] == ""
    assert pending_row[5] == "평가 전"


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
