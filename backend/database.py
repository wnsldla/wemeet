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


def _migrate_campaign_products() -> None:
    """Replace the single product_name column with an ordered product_names list.

    Existing values are split on separators so campaigns that packed several
    products into one field (e.g. "바디워시, 바디로션") keep them as list entries.
    """
    import json
    import re

    columns = {column["name"] for column in inspect(engine).get_columns("campaigns")}
    if "product_name" not in columns:
        return

    with engine.begin() as connection:
        if "product_names" not in columns:
            connection.execute(
                text("ALTER TABLE campaigns ADD COLUMN product_names JSON")
            )
        rows = connection.execute(
            text("SELECT id, product_name FROM campaigns")
        ).fetchall()
        for campaign_id, product_name in rows:
            names = [
                name.strip()
                for name in re.split(r"[,/·]|\band\b", str(product_name or ""))
                if name.strip()
            ]
            connection.execute(
                text("UPDATE campaigns SET product_names = :names WHERE id = :id"),
                {"names": json.dumps(names, ensure_ascii=False), "id": campaign_id},
            )
        connection.execute(text("ALTER TABLE campaigns DROP COLUMN product_name"))


def init_db() -> None:
    import models  # noqa: F401 - model metadata registration

    Base.metadata.create_all(bind=engine)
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
    # alternative_group_id, detection_method, and need_human_check were removed: every item is now
    # evaluated multimodally and routed by `group` alone. They are dropped so
    # their NOT NULL constraints stop blocking inserts on existing databases.
    for dropped_column in ("alternative_group_id", "detection_method", "need_human_check"):
        if dropped_column in columns:
            migrations.append(
                f"ALTER TABLE guideline_items DROP COLUMN {dropped_column}"
            )
    if migrations:
        with engine.begin() as connection:
            for statement in migrations:
                connection.execute(text(statement))

    _migrate_campaign_products()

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
