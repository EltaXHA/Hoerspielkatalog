from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.duplicate_repair import analyze_duplicate_tracks
from app.models import Episode, Series, Track
from app.series_variants import analyze_series_variants, canonical_series_name
from app.series_collections import (analyze_series_collections,
                                    collection_name_from_folder)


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


def test_database_backup_is_a_readable_sqlite_copy(tmp_path, monkeypatch):
    import sqlite3
    import app.database as database
    source = tmp_path / 'source.db'
    with sqlite3.connect(source) as connection:
        connection.execute('CREATE TABLE marker (value TEXT)')
        connection.execute("INSERT INTO marker VALUES ('safe')")
    monkeypatch.setattr(database, 'DATABASE_PATH', source)
    monkeypatch.setattr(database, 'DATABASE_URL', f'sqlite:///{source}')
    monkeypatch.setattr(database, 'BASE_DIR', tmp_path)
    backup = database.create_database_backup('test')
    assert backup and backup.is_file()
    with sqlite3.connect(backup) as connection:
        assert connection.execute('SELECT value FROM marker').fetchone()[0] == 'safe'


def test_cd_rip_is_detected_as_series_variant():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    target = Series(name='TKKG')
    source = Series(name='TKKG CD Rip')
    db.add_all([target, source])
    db.commit()
    proposals = analyze_series_variants(db)
    assert canonical_series_name('TKKG CD Rip') == 'TKKG'
    assert len(proposals) == 1
    assert proposals[0].target_name == 'TKKG'
    assert proposals[0].source_name == 'TKKG CD Rip'
    assert proposals[0].ready


def test_volume_collection_folders_are_proposed_as_separate_series():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    source = Series(name='Sherlock Holmes')
    db.add(source)
    db.flush()
    paths = [
        r'Z:\Sherlock Holmes\Sherlock Holmes - Die alten Fälle (Reloaded)_ Ultimative Sammlung Volume 1\001 - Fall 1_ Anfang.mp3',
        r'Z:\Sherlock Holmes\Sherlock Holmes & Co - Ultimative Sammlung Volume 1\001 - Folge 1_ Anfang.mp3',
    ]
    for index, path in enumerate(paths, 1):
        episode = Episode(series_id=source.id, source_key=f'collection-{index}',
                          episode_number='001', detected_title='Anfang', confidence=90)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id, original_path=path,
                     filename=path.rsplit('\\', 1)[-1], extension='mp3'))
    db.commit()
    proposals = analyze_series_collections(db)
    assert collection_name_from_folder(
        'Sherlock Holmes & Co - Ultimative Sammlung Volume 3') == 'Sherlock Holmes & Co'
    assert len(proposals) == 1
    assert {group.target_name for group in proposals[0].groups} == {
        'Sherlock Holmes - Die alten Fälle (Reloaded)', 'Sherlock Holmes & Co'}
    assert proposals[0].movable_episodes == 2


def test_collection_group_matching_source_name_stays_in_source_series():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    source = Series(name='Professor van Dusen')
    db.add(source)
    db.flush()
    folders = (
        'Professor van Dusen - Ultimative Sammlung Volume 1',
        'Professor van Dusen - Die neuen Fälle - Ultimative Sammlung Volume 1',
    )
    for index, folder in enumerate(folders, 1):
        episode = Episode(series_id=source.id, source_key=f'dusen-{index}',
                          episode_number=f'{index:03d}', detected_title='Test', confidence=90)
        db.add(episode)
        db.flush()
        path = rf'Z:\Professor van Dusen\{folder}\{index:03d} - Test.mp3'
        db.add(Track(episode_id=episode.id, original_path=path,
                     filename=f'{index:03d} - Test.mp3', extension='mp3'))
    db.commit()
    proposal = analyze_series_collections(db)[0]
    assert proposal.movable_episodes == 1
    assert proposal.unresolved_episodes == 1
    assert [group.target_name for group in proposal.groups] == [
        'Professor van Dusen - Die neuen Fälle']


def test_named_captain_future_subseries_are_proposed_separately():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    source = Series(name='Capitain Future')
    db.add(source)
    db.flush()
    folders = (
        'Captain Future',
        'Captain Future - Der Triumph',
        'Captain Future - Herausforderung',
        'Captain Future - The Return of Captain Future',
    )
    for index, folder in enumerate(folders, 1):
        episode = Episode(series_id=source.id, source_key=f'future-{index}',
                          episode_number='001', detected_title='Test', confidence=90)
        db.add(episode)
        db.flush()
        path = rf'Z:\Capitain Future (Poly)\{folder}\Captain Future - Folge 01 - Test\Track 01.mp3'
        db.add(Track(episode_id=episode.id, original_path=path,
                     filename='Track 01.mp3', extension='mp3'))
    db.commit()

    proposal = analyze_series_collections(db)[0]
    assert proposal.unresolved_episodes == 0
    assert {group.target_name for group in proposal.groups} == set(folders)
    assert proposal.movable_episodes == 4
