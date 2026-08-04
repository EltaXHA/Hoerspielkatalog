from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.duplicate_repair import analyze_duplicate_tracks
from app.models import Episode, Series, Track


def test_analysis_proposes_only_tracks_with_same_reparsed_episode_key():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    series = Series(name='TKKG CD Rip')
    db.add(series)
    db.flush()
    paths = [
        r'Z:\TKKG CD Rip\TKKG 001 - Die Jagd nach den Millionendieben\TKKG - 001 - Track 01 - Anfang.mp3',
        r'Z:\TKKG CD Rip\TKKG 001 - Die Jagd nach den Millionendieben\TKKG - 001 - Track 02 - Ende.mp3',
    ]
    for index, path in enumerate(paths, 1):
        episode = Episode(series_id=series.id, source_key=f'old-{index}', episode_number='001',
                          detected_title=f'Track {index}', confidence=80)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id, original_path=path, filename=path.rsplit('\\', 1)[-1],
                     extension='mp3'))
    db.commit()
    analysis = analyze_duplicate_tracks(db)
    assert analysis.total_proposals == 1
    assert analysis.proposals[0].track_count == 2
    assert analysis.proposals[0].episode_title == 'Die Jagd nach den Millionendieben'
