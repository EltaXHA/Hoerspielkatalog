from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.folder_browser import folder_series_detail, folder_series_overview
from app.models import Episode, Series, Track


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
