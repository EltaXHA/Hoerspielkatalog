from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Series


def get_or_create_series(db: Session, parsed, cover_path: str | None = None) -> Series:
    series = db.scalar(select(Series).where(Series.name == parsed.series_name))
    if series is None:
        series = Series(name=parsed.series_name, publisher=parsed.publisher,
                        year_text=parsed.year_text, cover_path=cover_path)
        db.add(series)
        db.flush()
    elif not series.cover_path and cover_path:
        series.cover_path = cover_path
    return series
