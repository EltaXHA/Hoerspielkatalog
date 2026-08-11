from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Episode, ReferenceEpisode, Series
from app.reference_catalog import (compare_catalog, import_reference_catalog,
                                   parse_reference_csv, preview_reference_catalog)


def make_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_reference_preview_does_not_write_and_import_is_idempotent():
    db = make_db()
    raw = "Serie;Nummer;Titel;Verlag;Jahr\nTestserie;1;Der Anfang;Europa;1985\n".encode()
    preview = preview_reference_catalog(db, raw)
    assert (preview.valid_count, preview.new_count) == (1, 1)
    assert db.scalar(select(func.count()).select_from(ReferenceEpisode)) == 0
    first = import_reference_catalog(db, raw)
    second = import_reference_catalog(db, raw)
    assert (first.imported, second.skipped) == (1, 1)
    assert db.scalar(select(func.count()).select_from(ReferenceEpisode)) == 1


def test_catalog_comparison_finds_missing_and_duplicates():
    db = make_db()
    series = Series(name="Testserie")
    db.add(series)
    db.flush()
    db.add_all([
        Episode(series_id=series.id, source_key="one", episode_number="001",
                detected_title="Der Anfang", confidence=90),
        Episode(series_id=series.id, source_key="two", episode_number="001",
                detected_title="Der Anfang neu", confidence=90),
        ReferenceEpisode(series_name="Testserie", episode_number="1", official_title="Der Anfang"),
        ReferenceEpisode(series_name="Testserie", episode_number="2", official_title="Die Fortsetzung"),
    ])
    db.commit()
    comparison = compare_catalog(db)
    assert comparison.matched_count == 1
    assert [item.episode_number for item in comparison.missing] == ["2"]
    assert len(comparison.duplicates) == 1


def test_bundled_a_team_catalog_contains_12_verified_episodes():
    from pathlib import Path
    path = Path(__file__).parents[1] / 'app' / 'static' / 'referenz-a-team.csv'
    rows, encoding = parse_reference_csv(path.read_bytes())
    assert encoding == 'utf-8'
    assert len(rows) == 12
    assert {row.series_name for row in rows} == {'A-Team'}
    assert [row.episode_number for row in rows] == [str(number) for number in range(1, 13)]
    assert all(row.valid and row.publisher == 'EUROPA' for row in rows)


def test_bundled_airwolf_catalog_contains_20_verified_episodes():
    from pathlib import Path
    path = Path(__file__).parents[1] / 'app' / 'static' / 'referenz-airwolf.csv'
    rows, encoding = parse_reference_csv(path.read_bytes())
    assert encoding == 'utf-8'
    assert len(rows) == 20
    assert {row.series_name for row in rows} == {'Airwolf'}
    assert [row.episode_number for row in rows] == [str(number) for number in range(1, 21)]
    assert all(row.valid and row.publisher == 'EUROPA' for row in rows)


def test_bundled_classics_catalog_contains_ten_complete_series():
    from collections import Counter
    from pathlib import Path
    path = Path(__file__).parents[1] / 'app' / 'static' / 'referenz-klassiker-paket-1.csv'
    rows, encoding = parse_reference_csv(path.read_bytes())
    assert encoding == 'utf-8'
    assert len(rows) == 77
    assert Counter(row.series_name for row in rows) == {
        'Commander Perkins': 9,
        'Computer-Kids': 6,
        'Cop & Co': 6,
        'Dallas': 10,
        'Detektiv Clipper': 2,
        'BraveStarr': 6,
        'Burg Schreckenstein': 5,
        'Funk-Füchse': 15,
        'Flash Gordon': 10,
        'Abenteuer-Serie': 8,
    }
    assert all(row.valid and row.publisher == 'EUROPA' for row in rows)


def test_bundled_second_classics_catalog_contains_eleven_series():
    from collections import Counter
    from pathlib import Path
    path = Path(__file__).parents[1] / 'app' / 'static' / 'referenz-klassiker-paket-2.csv'
    rows, encoding = parse_reference_csv(path.read_bytes())
    assert encoding == 'utf-8'
    assert len(rows) == 189
    assert Counter(row.series_name for row in rows) == {
        'ALF': 40,
        'Bestseller-Serie': 10,
        'Captian Blitz und seine Freunde': 24,
        'Carrera': 10,
        'Die Dr3i': 8,
        'Die Pizzabande': 7,
        'H G Francis Gruselserie alt 1-18': 18,
        'Hexe Schrumpeldei': 11,
        'Hui Buh, das Schloßgespenst': 23,
        'Knight Rider': 26,
        'Locke': 12,
    }
    assert all(row.valid for row in rows)
    blitz = [row for row in rows if row.series_name == 'Captian Blitz und seine Freunde']
    assert [row.episode_number for row in blitz] == [str(number) for number in range(1, 25)]
    assert {row.publisher for row in blitz[:11]} == {'Kiosk'}
    assert {row.publisher for row in blitz[11:]} == {'Maritim'}
