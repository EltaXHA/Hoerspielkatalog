from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.folder_browser import (_numbered_parent_folder, filter_folder_groups,
                                folder_series_detail, folder_series_overview,
                                summarize_folder_groups)
from app.models import Episode, FolderMediaStatus, Series, Track


def test_numbered_parent_folder_wins_over_internal_track_number():
    relative = ('1. Auflage Folgen 1-18', '15 - Horror Pop Sounds', '1501 - Horror Theme.mp3')
    assert _numbered_parent_folder(relative) == 15


def test_folder_view_uses_real_path_hierarchy_without_reinterpreting_it():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    series = Series(name='Vom Parser erkannter Name')
    db.add(series)
    db.flush()
    paths = (
        r'Z:\Capitain Future (Poly)\Captain Future\Captain Future - Folge 01 - Test\01.mp3',
        r'Z:\Capitain Future (Poly)\Captain Future - Der Triumph\Folge 01\01.mp3',
        r'Z:\Capitain Future (Poly)\Captain Future - Der Triumph\Folge 01\02.mp3',
    )
    for index, path in enumerate(paths):
        episode = Episode(series_id=series.id, source_key=str(index),
                          detected_title='Test', confidence=90)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id, original_path=path,
                     filename=path.rsplit('\\', 1)[-1], extension='mp3'))
    db.commit()

    overview = folder_series_overview(db)
    assert [(item.name, item.audio_files, len(item.child_folders)) for item in overview] == [
        ('Capitain Future (Poly)', 3, 2)]
    groups = folder_series_detail(db, 'Capitain Future (Poly)')
    assert [item.name for item in groups] == [
        'Captain Future', 'Captain Future - Der Triumph']
    triumph_entries = list(groups[1].entries.values())
    assert [(item.name, item.audio_files) for item in triumph_entries] == [('Folge 01', 2)]


def test_folder_search_cover_and_media_filters_use_folder_status():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    series = Series(name='Test')
    db.add(series)
    db.flush()
    for index, folder in enumerate(('Folge 01 - Start', 'Folge 02 - Ende'), 1):
        episode = Episode(series_id=series.id, source_key=str(index),
                          detected_title=folder, confidence=90)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id,
                     original_path=rf'Z:\Filterserie\{folder}\01.mp3',
                     filename='01.mp3', extension='mp3'))
    db.add(FolderMediaStatus(
        path_key=r'filterserie\folge 01 - start', mc=True,
        cover_path=r'Z:\Filterserie\Folge 01 - Start\cover.jpg'))
    db.commit()

    groups = folder_series_detail(db, 'Filterserie')
    summary = summarize_folder_groups(groups)
    assert (summary.entries, summary.with_cover, summary.missing_cover, summary.mc) == (2, 1, 1, 1)
    assert [item.name for item in filter_folder_groups(groups, query='Ende')] == [
        'Folge 02 - Ende']
    assert [item.name for item in filter_folder_groups(groups, cover='missing')] == [
        'Folge 02 - Ende']
    assert [item.name for item in filter_folder_groups(
        groups, cover='individual_missing')] == ['Folge 02 - Ende']
    assert [item.name for item in filter_folder_groups(groups, medium='mc')] == [
        'Folge 01 - Start']
    assert [item.name for item in filter_folder_groups(groups, medium='missing_mc')] == [
        'Folge 02 - Ende']


def test_direct_mc_side_files_are_split_into_individual_releases():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    series = Series(name='ALF')
    db.add(series)
    db.flush()
    filenames = (
        '01a Hallo, da bin ich.mp3', '01b Die Nacht, in der die Pizza kam.mp3',
        '02a Katzenjammer.mp3', '02b Großer Mann, was nun.mp3',
        '03 Eine komplette Folge.mp3',
    )
    for index, filename in enumerate(filenames):
        episode = Episode(series_id=series.id, source_key=str(index),
                          detected_title=filename, confidence=90)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id,
                     original_path=rf'Z:\ALF (Karussell)\Alf\{filename}',
                     filename=filename, extension='mp3'))
    db.commit()

    group = folder_series_detail(db, 'ALF (Karussell)')[0]
    entries = sorted(group.entries.values(), key=lambda item: item.name)
    assert len(entries) == 3
    assert entries[0].name == (
        'Folge 01 · Hallo, da bin ich / Die Nacht, in der die Pizza kam')
    assert entries[0].audio_files == 2
    assert entries[0].path_key == r'alf (karussell)\alf\folge 01'
    assert entries[2].name == 'Folge 03 · Eine komplette Folge'
