from pathlib import Path, PureWindowsPath

from mutagen.id3 import APIC, ID3
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.embedded_covers import read_embedded_cover, refresh_embedded_covers
from app.folder_browser import folder_series_detail
from app.models import Episode, FolderMediaStatus, Series, Track


def _write_tagged_mp3(path: Path, image: bytes, picture_type: int = 3) -> None:
    tags = ID3()
    tags.add(APIC(mime='image/jpeg', type=picture_type, desc='Cover', data=image))
    tags.save(path)


def test_read_embedded_cover_prefers_front_cover(tmp_path):
    audio = tmp_path / 'folge.mp3'
    tags = ID3()
    tags.add(APIC(mime='image/png', type=4, desc='Back', data=b'back-image'))
    tags.add(APIC(mime='image/jpeg', type=3, desc='Front', data=b'front-image'))
    tags.save(audio)

    cover = read_embedded_cover(audio)

    assert cover is not None
    assert cover.data == b'front-image'
    assert cover.extension == '.jpg'


def test_refresh_embedded_covers_keeps_media_status_and_caches_image(tmp_path, monkeypatch):
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    audio = tmp_path / 'A-Team 001.mp3'
    _write_tagged_mp3(audio, b'individual-cover')
    series = Series(name='A-Team')
    db.add(series)
    db.flush()
    episode = Episode(series_id=series.id, source_key='id3-test',
                      detected_title='Folge 1', confidence=90)
    db.add(episode)
    db.flush()
    # The first path component is the simple folder view's series folder.
    logical_path = str(audio)
    monkeypatch.setattr('app.settings.DEFAULT_COLLECTION_ROOT', str(tmp_path.parent))
    monkeypatch.setenv('HOERSPIELARCHIV_COLLECTION_ROOT', str(tmp_path.parent))
    db.add(Track(episode_id=episode.id, original_path=logical_path,
                 filename=audio.name, extension='mp3'))
    folder_series = PureWindowsPath(logical_path).parts[1]
    db.commit()
    path_key = next(iter(folder_series_detail(db, folder_series)[0].entries))
    db.add(FolderMediaStatus(path_key=path_key, mc=True))
    db.commit()

    found = refresh_embedded_covers(db, folder_series, tmp_path / 'cache')

    status = db.get(FolderMediaStatus, path_key)
    assert found == 1
    assert status is not None and status.mc
    assert status.embedded_cover_source == logical_path
    assert Path(status.embedded_cover_path).read_bytes() == b'individual-cover'


def test_read_embedded_cover_returns_none_for_file_without_id3(tmp_path):
    audio = tmp_path / 'ohne-cover.mp3'
    audio.write_bytes(b'not-an-id3-file')
    assert read_embedded_cover(audio) is None
