from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Track


def track_exists(db: Session, path: str) -> bool:
    return db.scalar(select(Track.id).where(Track.original_path == path)) is not None


def add_track(db: Session, release_id: int, parsed) -> Track:
    track = Track(episode_id=release_id, original_path=parsed.original_path,
                  filename=parsed.filename, extension=parsed.extension,
                  track_number=parsed.track_number, track_title=parsed.track_title,
                  part_label=parsed.part_label)
    db.add(track)
    return track
