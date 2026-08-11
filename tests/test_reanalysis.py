from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Episode, Series, Track
from app.reanalysis import analyze_existing_collection, normalize_edition_title


def make_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def add_track(db, episode, path):
    db.add(Track(episode_id=episode.id, original_path=path,
                 filename=path.rsplit("\\", 1)[-1], extension="mp3"))


def test_reanalysis_summarizes_safe_groups_per_series():
    db = make_db()
    series = Series(name="Captian Blitz und seine Freunde")
    db.add(series)
    db.flush()
    for index in (1, 2, 3):
        episode = Episode(series_id=series.id, source_key=f"blitz-{index}",
                          episode_number="010", detected_title=f"Teil {index}", confidence=80)
        db.add(episode)
        db.flush()
        add_track(db, episode,
                  rf"Z:\Captian Blitz und seine Freunde\Folge 10\{index:02d} - Folge 10_ Eine Falle, Teil {index}.mp3")
    db.commit()
    summary = analyze_existing_collection(db)[0]
    assert summary.series_name == "Captian Blitz und seine Freunde"
    assert len(summary.safe_proposals) == 1
    assert summary.affected_entries == 3
    assert summary.blocked_proposals == 0


def test_reanalysis_does_not_offer_overlapping_episode_groups():
    db = make_db()
    series = Series(name="Overlap-Test")
    db.add(series)
    db.flush()
    shared = Episode(series_id=series.id, source_key="shared", detected_title="Gemischt")
    first = Episode(series_id=series.id, source_key="first", detected_title="Eins")
    second = Episode(series_id=series.id, source_key="second", detected_title="Zwei")
    db.add_all([shared, first, second])
    db.flush()
    add_track(db, shared, r"Z:\Overlap-Test\001 - Eins\01 - Anfang.mp3")
    add_track(db, shared, r"Z:\Overlap-Test\002 - Zwei\01 - Anfang.mp3")
    add_track(db, first, r"Z:\Overlap-Test\001 - Eins\02 - Ende.mp3")
    add_track(db, second, r"Z:\Overlap-Test\002 - Zwei\02 - Ende.mp3")
    db.commit()
    assert analyze_existing_collection(db) == []


def test_matching_mc_and_multitrack_editions_are_proposed_after_track_cleanup():
    db = make_db()
    series = Series(name="Captain Blitz und seine Freunde")
    db.add(series)
    db.flush()
    digital = Episode(series_id=series.id, source_key="digital-10", episode_number="010",
                      detected_title="Eine Falle für Pferdediebe", confidence=100)
    mc = Episode(series_id=series.id, source_key="mc-10", episode_number="010",
                 detected_title="Eine.Falle.fuer.Pferdediebe", confidence=90)
    db.add_all([digital, mc])
    db.flush()
    for index in (1, 2):
        add_track(db, digital, rf"Z:\Captain Blitz\Folge 10\{index:02d} - Teil.mp3")
    add_track(db, mc, r"Z:\Captain Blitz\MC Version\Captain.Blitz.10.Eine.Falle.fuer.Pferdediebe.mp3")
    db.commit()
    summary = analyze_existing_collection(db)[0]
    assert summary.safe_proposals == []
    assert len(summary.edition_proposals) == 1
    assert summary.edition_proposals[0].episode_ids == sorted([digital.id, mc.id])
    assert summary.edition_proposals[0].track_count == 3
    assert normalize_edition_title(digital.detected_title) == normalize_edition_title(mc.detected_title)


def test_same_number_with_different_ab_titles_is_not_an_edition_match():
    db = make_db()
    series = Series(name="Sherlock Holmes Europa")
    db.add(series)
    db.flush()
    db.add_all([
        Episode(series_id=series.id, source_key="003a", episode_number="003",
                detected_title="Im Dienste ihrer Majestät", confidence=90),
        Episode(series_id=series.id, source_key="003b", episode_number="003",
                detected_title="Das Familienritual", confidence=90),
    ])
    db.commit()
    assert analyze_existing_collection(db) == []


def test_reanalysis_proposes_safe_metadata_refresh_for_single_episode():
    db = make_db()
    series = Series(name="Asterix Karussell")
    db.add(series)
    db.flush()
    episode = Episode(series_id=series.id, source_key="asterix-review",
                      detected_title="Asterix - 01 der Gallier",
                      recognition_status="review", confidence=25)
    db.add(episode)
    db.flush()
    add_track(db, episode, r"Z:\Asterix Karussell\Asterix - 01 der Gallier.mp3")
    db.commit()
    summary = analyze_existing_collection(db)[0]
    assert summary.automatic_groups == 0
    assert summary.metadata_updates == 1
    proposal = summary.metadata_proposals[0]
    assert proposal.episode_number == "001"
    assert proposal.episode_title == "der Gallier"
