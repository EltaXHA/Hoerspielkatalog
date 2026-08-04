from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.importers import import_directory_listing
from app.models import Episode, Series, Track


def test_import_is_idempotent():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    raw = "Z:\\Testserie\\Folge 001 - Der Anfang.mp3".encode()
    first = import_directory_listing(db, raw, "listing.txt")
    second = import_directory_listing(db, raw, "listing.txt")
    assert (first.imported, second.skipped) == (1, 1)
    assert db.scalar(select(func.count()).select_from(Series)) == 1
    assert db.scalar(select(func.count()).select_from(Episode)) == 1
    assert db.scalar(select(func.count()).select_from(Track)) == 1
