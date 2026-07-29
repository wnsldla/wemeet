import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import Base, get_db  # noqa: E402
from main import app  # noqa: E402
import models  # noqa: E402, F401
from routers import guidelines, videos  # noqa: E402
from services.guideline_normalizer import normalize_guidelines  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(videos, "UPLOAD_DIR", upload_dir)
    monkeypatch.setenv("VIDEO_FRAME_ANALYSIS", "off")
    # Most legacy API-flow tests use small placeholder byte strings instead of
    # real MP4 fixtures. Keep those tests focused on the API/DB behavior; the
    # strict production inspector has dedicated tests in
    # test_video_upload_validation.py.
    monkeypatch.setattr(videos, "_inspect_uploaded_mp4", lambda _path: 30.0)
    monkeypatch.setattr(
        guidelines,
        "normalize_with_clova",
        lambda text, _filename="manual-input.txt": [
            {
                **item,
                "source_page": "",
                "original_clause": item["requirement_text"],
            }
            for item in normalize_guidelines(text)
        ],
    )
    test_client = TestClient(app)
    yield test_client
    test_client.close()
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()
