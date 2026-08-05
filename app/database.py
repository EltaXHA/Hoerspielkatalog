import os
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv(
    "HOERSPIELARCHIV_DATABASE_URL", f"sqlite:///{BASE_DIR / 'hoerspielkatalog.db'}")
DATABASE_PATH = (Path(DATABASE_URL.removeprefix("sqlite:///"))
                 if DATABASE_URL.startswith("sqlite:///") else BASE_DIR / "hoerspielkatalog.db")

engine_options = {"connect_args": {"check_same_thread": False}}
if DATABASE_URL in {"sqlite://", "sqlite:///:memory:"}:
    engine_options["poolclass"] = StaticPool
engine = create_engine(DATABASE_URL, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def create_database_backup(label: str = "backup") -> Path | None:
    """Erzeugt vor riskanteren Stapeländerungen ein konsistentes SQLite-Backup."""
    if not DATABASE_URL.startswith("sqlite:///") or not DATABASE_PATH.is_file():
        return None
    backup_dir = BASE_DIR / "backups"
    backup_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = backup_dir / f"hoerspielkatalog-{label}-{timestamp}.db"
    source = sqlite3.connect(DATABASE_PATH)
    destination = sqlite3.connect(backup_path)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return backup_path
