from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.completeness import completeness_by_series
from app.database import Base
from app.folder_browser import folder_series_overview
from app.models import Episode, ReferenceEpisode, Series, Track


def test_completeness_only_claims_complete_with_numbered_reference():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    series = Series(name='A-Team')
    unverified = Series(name='Airwolf')
    db.add_all((series, unverified))
    db.flush()
    for owner, root, count in ((series, 'A-Team (EUROPA 1990)', 2),
                               (unverified, 'Airwolf', 3)):
        for number in range(1, count + 1):
            episode = Episode(
                series_id=owner.id, source_key=f'{root}-{number}',
                episode_number=f'{number:03d}', detected_title='Test', confidence=90,
            )
            db.add(episode)
            db.flush()
            db.add(Track(
                episode_id=episode.id,
                original_path=rf'Z:\{root}\Folge {number:03d}\01.mp3',
                filename='01.mp3', extension='mp3',
            ))
    for number in range(1, 4):
        db.add(ReferenceEpisode(
            series_name='A-Team', episode_number=str(number),
            official_title=f'Folge {number}',
        ))
    db.commit()

    rows = folder_series_overview(db)
    statuses = completeness_by_series(db, rows)

    assert statuses['A-Team (EUROPA 1990)'].state == 'missing'
    assert statuses['A-Team (EUROPA 1990)'].missing_numbers == ('3',)
    assert statuses['Airwolf'].state == 'unverified'

    third = Episode(
        series_id=series.id, source_key='A-Team-3', episode_number='003',
        detected_title='Test', confidence=90,
    )
    db.add(third)
    db.flush()
    db.add(Track(
        episode_id=third.id,
        original_path=r'Z:\A-Team (EUROPA 1990)\Folge 003\01.mp3',
        filename='01.mp3', extension='mp3',
    ))
    db.commit()

    rows = folder_series_overview(db)
    statuses = completeness_by_series(db, rows)
    assert statuses['A-Team (EUROPA 1990)'].state == 'complete'
