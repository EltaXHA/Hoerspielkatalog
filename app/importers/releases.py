from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Episode


def get_or_create_release(db: Session, series_id: int, parsed, cover_path: str | None = None) -> tuple[Episode, bool]:
    release = db.scalar(select(Episode).where(Episode.series_id == series_id,
                                               Episode.source_key == parsed.episode_key))
    if release is not None:
        return release, False
    release = Episode(series_id=series_id, source_key=parsed.episode_key,
                      episode_number=parsed.episode_number, detected_title=parsed.episode_title,
                      publisher=parsed.publisher, year_text=parsed.year_text, cover_path=cover_path,
                      recognition_status=parsed.recognition_status, confidence=parsed.confidence)
    db.add(release)
    db.flush()
    return release, True
