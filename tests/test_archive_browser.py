from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.archive_browser import SearchFilters, archive_statistics, search_archive
from app.database import Base
from app.models import Episode, MediaItem, Series, Track


def make_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_search_combines_text_status_and_medium_filters():
    db = make_db()
    series = Series(name="Suchserie")
    db.add(series)
    db.flush()
    first = Episode(series_id=series.id, source_key="search-1", episode_number="001",
                    detected_title="Der blaue Diamant", heard=True, favorite=True,
                    recognition_status="corrected", confidence=100)
    second = Episode(series_id=series.id, source_key="search-2", episode_number="002",
                     detected_title="Der rote Rubin", recognition_status="recognized", confidence=90)
    db.add_all([first, second])
    db.flush()
    db.add(Track(episode_id=first.id, original_path=r"Z:\Suchserie\diamant.mp3",
                 filename="diamant.mp3", extension="mp3"))
    db.add(MediaItem(episode_id=first.id, medium="cd", owned=True))
    db.commit()
    result = search_archive(db, SearchFilters(
        q="Diamant", heard="yes", favorite="yes", medium="cd", status="corrected"))
    assert result.total == 1
    assert result.episodes[0].id == first.id
    assert search_archive(db, SearchFilters(q="Rubin", medium="cd")).total == 0


def test_statistics_count_collection_status_and_media():
    db = make_db()
    series = Series(name="Statistikserie")
    db.add(series)
    db.flush()
    heard = Episode(series_id=series.id, source_key="stats-1", detected_title="Gehört",
                    heard=True, favorite=True, recognition_status="recognized", confidence=90)
    review = Episode(series_id=series.id, source_key="stats-2", detected_title="Prüfen",
                     wishlist=True, recognition_status="review", confidence=20)
    db.add_all([heard, review])
    db.flush()
    db.add(Track(episode_id=heard.id, original_path=r"Z:\Stats\one.mp3",
                 filename="one.mp3", extension="mp3"))
    db.add(MediaItem(episode_id=review.id, medium="mc", owned=True))
    db.commit()
    stats = archive_statistics(db)
    assert (stats.series, stats.episodes, stats.tracks) == (1, 2, 1)
    assert (stats.heard, stats.unheard, stats.favorites, stats.wishlist, stats.review) == (1, 1, 1, 1, 1)
    assert stats.media_counts["digital"] == 1
    assert stats.media_counts["mc"] == 1
