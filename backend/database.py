import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_URL = f"sqlite:///{(BASE_DIR / 'wemeet.db').as_posix()}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _normalize_product_names(value, *, fallback: bool = True) -> list[str]:
    import json
    import re

    if isinstance(value, str):
        stripped = value.strip()
        try:
            decoded = json.loads(stripped)
        except (TypeError, json.JSONDecodeError):
            decoded = stripped
    else:
        decoded = value

    if isinstance(decoded, list):
        raw_names = decoded
    else:
        raw_names = re.split(r"[,/·]|\band\b|&", str(decoded or ""))

    names = []
    for raw_name in raw_names:
        name = str(raw_name or "").strip()
        if name:
            names.append(name)
        if len(names) == 3:
            break
    return names or (["미지정 제품"] if fallback else [])


def _migrate_campaign_products() -> None:
    """Backfill product_names and drop the legacy product_name column."""
    import json

    columns = {column["name"] for column in inspect(engine).get_columns("campaigns")}
    if "product_names" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE campaigns ADD COLUMN product_names JSON"))
        columns.add("product_names")

    with engine.begin() as connection:
        if "product_name" in columns:
            rows = connection.execute(
                text("SELECT id, product_name, product_names FROM campaigns")
            ).fetchall()
            for campaign_id, product_name, product_names in rows:
                names = (
                    _normalize_product_names(product_names, fallback=False)
                    or _normalize_product_names(product_name)
                )
                connection.execute(
                    text("UPDATE campaigns SET product_names = :names WHERE id = :id"),
                    {"names": json.dumps(names, ensure_ascii=False), "id": campaign_id},
                )
            connection.execute(text("ALTER TABLE campaigns DROP COLUMN product_name"))
            return

        rows = connection.execute(text("SELECT id, product_names FROM campaigns")).fetchall()
        for campaign_id, product_names in rows:
            names = _normalize_product_names(product_names)
            connection.execute(
                text("UPDATE campaigns SET product_names = :names WHERE id = :id"),
                {"names": json.dumps(names, ensure_ascii=False), "id": campaign_id},
            )


def init_db() -> None:
    import models  # noqa: F401 - model metadata registration

    Base.metadata.create_all(bind=engine)
    campaign_columns = {
        column["name"] for column in inspect(engine).get_columns("campaigns")
    }
    campaign_migrations: list[str] = []
    # Neither field is referenced by the prompts or the evaluation payload, so
    # they are dropped rather than carried as always-empty columns.
    for dropped_column in ("creator_native_language", "official_event_name"):
        if dropped_column in campaign_columns:
            campaign_migrations.append(
                f"ALTER TABLE campaigns DROP COLUMN {dropped_column}"
            )
    if campaign_migrations:
        with engine.begin() as connection:
            for statement in campaign_migrations:
                connection.execute(text(statement))
    _migrate_campaign_products()

    columns = {column["name"] for column in inspect(engine).get_columns("guideline_items")}
    migrations: list[str] = []
    if "source_page" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN source_page VARCHAR(80) NOT NULL DEFAULT ''"
        )
    if "original_clause" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN original_clause TEXT NOT NULL DEFAULT ''"
        )
    if "applicable_product" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN applicable_product VARCHAR(100) NOT NULL DEFAULT 'UNSPECIFIED'"
        )
    # Dropped concepts: every item is judged multimodally and routed by `group`
    # alone, and OR groups no longer exist. Their NOT NULL constraints would
    # otherwise block inserts on existing databases.
    for dropped_column in ("detection_method", "need_human_check", "alternative_group_id"):
        if dropped_column in columns:
            migrations.append(
                f"ALTER TABLE guideline_items DROP COLUMN {dropped_column}"
            )
    if migrations:
        with engine.begin() as connection:
            for statement in migrations:
                connection.execute(text(statement))

    video_result_columns = {
        column["name"] for column in inspect(engine).get_columns("video_results")
    }
    video_result_migrations: list[str] = []
    if "evaluation_status" not in video_result_columns:
        video_result_migrations.append(
            "ALTER TABLE video_results ADD COLUMN evaluation_status "
            "VARCHAR(20) NOT NULL DEFAULT 'success'"
        )
    if "evaluation_error" not in video_result_columns:
        video_result_migrations.append(
            "ALTER TABLE video_results ADD COLUMN evaluation_error "
            "TEXT NOT NULL DEFAULT ''"
        )
    if video_result_migrations:
        with engine.begin() as connection:
            for statement in video_result_migrations:
                connection.execute(text(statement))
