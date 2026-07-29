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


def init_db() -> None:
    import models  # noqa: F401 - model metadata registration

    Base.metadata.create_all(bind=engine)
    campaign_columns = {
        column["name"] for column in inspect(engine).get_columns("campaigns")
    }
    campaign_migrations: list[str] = []
    if "creator_native_language" not in campaign_columns:
        campaign_migrations.append(
            "ALTER TABLE campaigns ADD COLUMN creator_native_language "
            "VARCHAR(100) NOT NULL DEFAULT ''"
        )
    if "official_event_name" not in campaign_columns:
        campaign_migrations.append(
            "ALTER TABLE campaigns ADD COLUMN official_event_name "
            "VARCHAR(250) NOT NULL DEFAULT ''"
        )
    if campaign_migrations:
        with engine.begin() as connection:
            for statement in campaign_migrations:
                connection.execute(text(statement))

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
    if "alternative_group_id" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN alternative_group_id VARCHAR(30) NOT NULL DEFAULT ''"
        )
    if "applicable_product" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN applicable_product VARCHAR(100) NOT NULL DEFAULT 'UNSPECIFIED'"
        )
    if "need_human_check" not in columns:
        migrations.append(
            "ALTER TABLE guideline_items ADD COLUMN need_human_check BOOLEAN NOT NULL DEFAULT 0"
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
