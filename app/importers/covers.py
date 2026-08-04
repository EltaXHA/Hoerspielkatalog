from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Series
from ..parser import COVER_NAMES_ORDERED, _metadata_from_series_folder


def refresh_cover_paths(db: Session, collection_root: str = "Z:\\") -> int:
    root = Path(collection_root)
    if not root.is_dir():
        return 0
    updated = 0
    by_name = {item.name.casefold(): item for item in db.scalars(select(Series)).all()}
    for series_dir in root.iterdir():
        if not series_dir.is_dir():
            continue
        clean_name, _, _ = _metadata_from_series_folder(series_dir.name)
        series = by_name.get(clean_name.casefold())
        if not series:
            continue
        files = {item.name.casefold(): item for item in series_dir.iterdir() if item.is_file()}
        candidate = next((files[name] for name in COVER_NAMES_ORDERED if name in files), None)
        if candidate and series.cover_path != str(candidate):
            series.cover_path = str(candidate)
            updated += 1
    db.commit()
    return updated
