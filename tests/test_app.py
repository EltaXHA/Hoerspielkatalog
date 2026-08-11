import re

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import (AppSetting, Episode, FolderMediaStatus, LearningRule, MediaItem,
                        ReferenceEpisode, Series, Track)
from app.preview_store import MAX_UPLOAD_BYTES
from app.auth import (AUTH_PASSWORD_KEY, AUTH_SECRET_KEY, AUTH_USERNAME_KEY,
                      SESSION_COOKIE)
from sqlalchemy import func, select


def test_dashboard_is_runnable():
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "Hörspielarchiv" in response.text
    assert "Ordnerübersicht" in response.text
    assert 'href="/static/style.css"' in response.text
    assert 'href="http://testserver/static/style.css"' not in response.text
    assert 'Fehlende Folgen prüfen' in response.text
    with TestClient(app) as client:
        catalog = client.get('/catalog')
    assert catalog.status_code == 200


def test_completeness_page_is_available():
    with TestClient(app) as client:
        response = client.get('/completeness', params={'q': 'kein-treffer'})
    assert response.status_code == 200
    assert 'Welche Folgen fehlen?' in response.text


def test_health_endpoint_is_lightweight_and_available():
    with TestClient(app) as client:
        response = client.get('/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


def test_access_can_be_configured_and_protects_archive():
    keys = (AUTH_USERNAME_KEY, AUTH_PASSWORD_KEY, AUTH_SECRET_KEY)
    with SessionLocal() as db:
        previous = {key: db.get(AppSetting, key).value
                    for key in keys if db.get(AppSetting, key)}
        for key in keys:
            setting = db.get(AppSetting, key)
            if setting:
                db.delete(setting)
        db.commit()
    try:
        with TestClient(app) as client:
            setup_page = client.get('/auth/setup')
            assert setup_page.status_code == 200
            assert 'Zugang einrichten' in setup_page.text

            setup = client.post('/auth/setup', data={
                'username': 'archiv-admin',
                'password': 'eine-sehr-lange-testphrase',
                'password_confirm': 'eine-sehr-lange-testphrase',
            }, follow_redirects=False)
            assert setup.status_code == 303
            assert SESSION_COOKIE in setup.cookies

            client.cookies.clear()
            protected = client.get('/', follow_redirects=False)
            assert protected.status_code == 303
            assert protected.headers['location'].startswith('/auth/login')

            failed = client.post('/auth/login', data={
                'username': 'archiv-admin', 'password': 'falsch', 'next_path': '/',
            })
            assert failed.status_code == 401

            logged_in = client.post('/auth/login', data={
                'username': 'archiv-admin',
                'password': 'eine-sehr-lange-testphrase',
                'next_path': '//example.invalid',
            }, follow_redirects=False)
            assert logged_in.status_code == 303
            assert logged_in.headers['location'] == '/'
            assert client.get('/').status_code == 200

            logged_out = client.post('/auth/logout', follow_redirects=False)
            assert logged_out.status_code == 303
            assert client.get('/', follow_redirects=False).status_code == 303

        with SessionLocal() as db:
            stored = db.get(AppSetting, AUTH_PASSWORD_KEY)
            assert stored and 'eine-sehr-lange-testphrase' not in stored.value
            assert stored.value.startswith('pbkdf2_sha256$')
    finally:
        with SessionLocal() as db:
            for key in keys:
                setting = db.get(AppSetting, key)
                if setting:
                    db.delete(setting)
            for key, value in previous.items():
                db.add(AppSetting(key=key, value=value))
            db.commit()


def test_dashboard_offers_background_id3_scan(monkeypatch):
    monkeypatch.setattr('app.main.cover_scan_job.status', lambda: {
        'state': 'idle', 'total': 0, 'processed': 0, 'covers_found': 0,
        'current_series': '', 'error': '',
    })
    started_with = []
    monkeypatch.setattr(
        'app.main.cover_scan_job.start',
        lambda names, cache: started_with.append(names) or True,
    )
    with TestClient(app) as client:
        page = client.get('/')
        response = client.post('/folders/embedded-covers/all', follow_redirects=False)

    assert 'Alle ID3-Cover prüfen' in page.text
    assert response.status_code == 303
    assert response.headers['location'] == '/?id3_scan=started'
    assert started_with and isinstance(started_with[0], list)


def test_dashboard_shows_total_physical_media_counts():
    path_key = 'physical-dashboard-count-test'
    with SessionLocal() as db:
        db.add(FolderMediaStatus(path_key=path_key, mc=True, cd=True, lp=False))
        db.commit()
    try:
        with TestClient(app) as client:
            page = client.get('/')
        assert re.search(r'<strong>\d+</strong><span>MC vorhanden</span>', page.text)
        assert re.search(r'<strong>\d+</strong><span>CD vorhanden</span>', page.text)
        assert re.search(r'<strong>\d+</strong><span>LP vorhanden</span>', page.text)
    finally:
        with SessionLocal() as db:
            status = db.get(FolderMediaStatus, path_key)
            if status:
                db.delete(status)
                db.commit()


def test_physical_dashboard_stat_filters_series_and_forwards_medium():
    series_name = 'Physical-Filter-Web-Test'
    path_key = rf'{series_name.casefold()}\folge 01'
    with SessionLocal() as db:
        series = Series(name=series_name)
        db.add(series)
        db.flush()
        series_id = series.id
        episode = Episode(series_id=series.id, source_key='physical-filter',
                          detected_title='Folge 01', confidence=90)
        db.add(episode)
        db.flush()
        db.add(Track(episode_id=episode.id,
                     original_path=rf'Z:\{series_name}\Folge 01\01.mp3',
                     filename='01.mp3', extension='mp3'))
        db.add(FolderMediaStatus(path_key=path_key, mc=True))
        db.commit()
    try:
        with TestClient(app) as client:
            page = client.get('/', params={'physical': 'mc'})
        assert 'Filter: MC vorhanden' in page.text
        assert series_name in page.text
        assert f'medium=mc' in page.text
    finally:
        with SessionLocal() as db:
            status = db.get(FolderMediaStatus, path_key)
            if status:
                db.delete(status)
            db.delete(db.get(Series, series_id))
            db.commit()


def test_manual_folder_cover_has_priority_over_embedded_cover(monkeypatch, tmp_path):
    path_key = 'cover-priority-web-test'
    manual = tmp_path / 'manual.jpg'
    embedded = tmp_path / 'embedded.jpg'
    manual.write_bytes(b'manual-cover')
    embedded.write_bytes(b'embedded-cover')
    with SessionLocal() as db:
        db.add(FolderMediaStatus(
            path_key=path_key, cover_path=str(manual),
            embedded_cover_path=str(embedded)))
        db.commit()
    monkeypatch.setattr('app.main._safe_local_cover', lambda path, root: manual)
    monkeypatch.setattr(
        'app.main._safe_private_cover', lambda path, root: embedded if path else None)
    try:
        with TestClient(app) as client:
            response = client.get('/folders/cover', params={'path_key': path_key})
        assert response.status_code == 200
        assert response.content == b'manual-cover'
    finally:
        with SessionLocal() as db:
            status = db.get(FolderMediaStatus, path_key)
            if status:
                db.delete(status)
                db.commit()


def test_private_cover_migrates_legacy_windows_cache_path(tmp_path):
    from app.main import _safe_private_cover

    cache = tmp_path / 'private_covers'
    cache.mkdir()
    expected = cache / 'abc123.jpg'
    expected.write_bytes(b'cover')

    result = _safe_private_cover(
        r'H:\Projekte\Hoerspielarchiv\private_covers\abc123.jpg', cache)

    assert result == expected.resolve()


def test_folder_media_status_can_be_saved_without_changing_catalog_media():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Folder-Media-Web-Test')
            db.add(series)
            db.flush()
            episode = Episode(series_id=series.id, source_key='folder-media',
                              detected_title='Test', confidence=90)
            db.add(episode)
            db.flush()
            db.add(Track(episode_id=episode.id,
                         original_path=r'Z:\Folder-Media-Web-Test\Folge 01\01.mp3',
                         filename='01.mp3', extension='mp3'))
            db.commit()
            episode_id = episode.id
            series_id = series.id
        response = client.post('/folders/media', data={
            'name': 'Folder-Media-Web-Test',
            'path_key': r'folder-media-web-test\folge 01',
            'mc': 'on', 'cd': 'on',
            'return_q': 'Folge', 'return_cover': 'missing',
            'return_medium': 'mc', 'open_group': 'Folge 01',
            'anchor': 'entry-test',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'q=Folge' in response.headers['location']
        assert 'cover=missing' in response.headers['location']
        assert 'medium=mc' in response.headers['location']
        assert response.headers['location'].endswith('#entry-test')
    with SessionLocal() as db:
        status = db.get(FolderMediaStatus, r'folder-media-web-test\folge 01')
        assert status and status.mc and status.cd and not status.lp
        assert db.scalar(select(func.count()).select_from(MediaItem).where(
            MediaItem.episode_id == episode_id)) == 0
        db.delete(status)
        db.delete(db.get(Series, series_id))
        db.commit()


def test_folder_media_can_be_added_to_all_displayed_entries_at_once():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Folder-Bulk-Media-Web-Test')
            db.add(series)
            db.flush()
            series_id = series.id
            keys = []
            for index in (1, 2):
                episode = Episode(series_id=series.id, source_key=f'bulk-{index}',
                                  detected_title=f'Folge {index}', confidence=90)
                db.add(episode)
                db.flush()
                folder = f'Folge {index:02d}'
                db.add(Track(episode_id=episode.id,
                             original_path=rf'Z:\Folder-Bulk-Media-Web-Test\{folder}\01.mp3',
                             filename='01.mp3', extension='mp3'))
                keys.append(rf'folder-bulk-media-web-test\{folder.casefold()}')
            db.commit()
        response = client.post('/folders/media/bulk', data={
            'name': 'Folder-Bulk-Media-Web-Test',
            'path_keys': keys,
            'mc': 'on',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'saved=bulk' in response.headers['location']
        assert 'updated=2' in response.headers['location']
    with SessionLocal() as db:
        statuses = [db.get(FolderMediaStatus, key) for key in keys]
        assert all(status and status.mc and not status.lp and not status.cd
                   for status in statuses)
        for status in statuses:
            db.delete(status)
        db.delete(db.get(Series, series_id))
        db.commit()


def test_folder_media_can_be_added_for_episode_number_range():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Folder-Range-Media-Web-Test')
            db.add(series)
            db.flush()
            series_id = series.id
            keys = []
            for index in range(1, 5):
                episode = Episode(
                    series_id=series.id, source_key=f'range-{index}',
                    episode_number=f'{index:03d}', detected_title=f'Folge {index}',
                    confidence=90,
                )
                db.add(episode)
                db.flush()
                filename = f'Serie {index:03d} - Test.mp3'
                db.add(Track(
                    episode_id=episode.id,
                    original_path=rf'Z:\Folder-Range-Media-Web-Test\{filename}',
                    filename=filename, extension='mp3',
                ))
                keys.append(rf'folder-range-media-web-test\{filename}'.casefold())
            db.commit()
        page = client.get('/folders/series', params={
            'name': 'Folder-Range-Media-Web-Test',
        })
        assert 'Folgenbereich gemeinsam markieren' in page.text
        response = client.post('/folders/media/range', data={
            'name': 'Folder-Range-Media-Web-Test',
            'episode_from': '1', 'episode_to': '3', 'mc': 'on',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'saved=range' in response.headers['location']
        assert 'updated=3' in response.headers['location']
    with SessionLocal() as db:
        statuses = [db.get(FolderMediaStatus, key) for key in keys]
        assert all(status and status.mc for status in statuses[:3])
        assert statuses[3] is None
        for status in statuses:
            if status:
                db.delete(status)
        db.delete(db.get(Series, series_id))
        db.commit()


def test_review_page_is_paginated_and_filterable():
    with TestClient(app) as client:
        response = client.get('/review', params={'q': 'kein-solcher-review-eintrag'})
    assert response.status_code == 200
    assert '0 Einträge zu prüfen' in response.text


def test_search_and_statistics_pages_are_available():
    with TestClient(app) as client:
        search = client.get('/search', params={'q': 'nicht-vorhandener-testbegriff'})
        statistics = client.get('/statistics')
    assert search.status_code == 200
    assert 'Archiv durchsuchen' in search.text
    assert 'Keine passenden Folgen gefunden' in search.text
    assert statistics.status_code == 200
    assert 'Sammlungsstatistik' in statistics.text


def test_reanalysis_page_and_confirmed_series_processing():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Reanalysis-Web-Test')
            db.add(series)
            db.flush()
            episode_ids = []
            for index in (1, 2):
                episode = Episode(series_id=series.id, source_key=f'reanalysis-{index}',
                                  episode_number='001', detected_title=f'Teil {index}', confidence=80)
                db.add(episode)
                db.flush()
                episode_ids.append(episode.id)
                path = rf'Z:\Reanalysis-Web-Test\001 - Pilot\{index:02d} - Teil.mp3'
                db.add(Track(episode_id=episode.id, original_path=path,
                             filename=f'{index:02d} - Teil.mp3', extension='mp3'))
            db.commit()
            series_id = series.id
        page = client.get('/reanalysis')
        assert page.status_code == 200
        assert 'Reanalysis-Web-Test' in page.text
        response = client.post('/reanalysis/apply', data={'series_id': series_id},
                               follow_redirects=False)
        assert response.status_code == 303
        assert 'processed=1' in response.headers['location']
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Episode).where(
            Episode.series_id == series_id)) == 1


def test_series_can_be_renamed_from_reanalysis():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Captian Rename Test')
            db.add(series)
            db.commit()
            series_id = series.id
        response = client.post(f'/series/{series_id}/rename', data={
            'name': 'Captain Rename Test', 'return_to': 'reanalysis',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['location'] == '/reanalysis?renamed=1'
    with SessionLocal() as db:
        assert db.get(Series, series_id).name == 'Captain Rename Test'


def test_reanalysis_applies_safe_single_episode_metadata_update():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Metadata-Refresh-Web-Test')
            db.add(series)
            db.flush()
            episode = Episode(series_id=series.id, source_key='metadata-refresh',
                              detected_title='Testserie - 07 Der neue Titel',
                              recognition_status='review', confidence=25)
            db.add(episode)
            db.flush()
            db.add(Track(episode_id=episode.id,
                         original_path=r'Z:\Metadata-Refresh-Web-Test\Testserie - 07 Der neue Titel.mp3',
                         filename='Testserie - 07 Der neue Titel.mp3', extension='mp3'))
            db.commit()
            series_id, episode_id = series.id, episode.id
        response = client.post('/reanalysis/apply', data={'series_id': series_id},
                               follow_redirects=False)
        assert response.status_code == 303
        assert 'updated=1' in response.headers['location']
    with SessionLocal() as db:
        refreshed = db.get(Episode, episode_id)
        assert refreshed.episode_number == '007'
        assert refreshed.detected_title == 'Der neue Titel'
        assert refreshed.recognition_status == 'recognized'


def test_openapi_is_available():
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Hörspielarchiv"


def test_large_collection_list_limit_is_100_mb():
    assert MAX_UPLOAD_BYTES == 100 * 1024 * 1024


def test_import_requires_preview_before_database_write():
    with TestClient(app) as client:
        with SessionLocal() as db:
            before = db.scalar(select(func.count()).select_from(Track)) or 0
        response = client.post('/import', files={
            'upload': ('listing.txt', b'Z:\\Preview-Test\\001 - Anfang.mp3', 'text/plain')
        })
        assert response.status_code == 200
        assert 'Importvorschau' in response.text
        with SessionLocal() as db:
            assert (db.scalar(select(func.count()).select_from(Track)) or 0) == before


def test_confirmed_preview_is_imported_once():
    path = b'Z:\\Confirm-Test\\009 - Nur nach Bestaetigung.mp3'
    with TestClient(app) as client:
        preview = client.post('/import', files={'upload': ('confirm.txt', path, 'text/plain')})
        token = re.search(r'name="token" value="([a-f0-9]+)"', preview.text).group(1)
        confirmed = client.post('/import/confirm', data={'token': token}, follow_redirects=False)
        assert confirmed.status_code == 303
        expired = client.post('/import/confirm', data={'token': token}, follow_redirects=False)
        assert expired.headers['location'].startswith('/import?error=')
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Track).where(
            Track.original_path == path.decode())) == 1


def test_collection_root_and_learning_rules_are_manageable():
    with TestClient(app) as client:
        response = client.post('/settings/collection-root', data={'collection_root': r'Y:\\Archiv'},
                               follow_redirects=False)
        assert response.status_code == 303
        response = client.post('/rules', data={
            'rule_type': 'series_name', 'pattern': 'Alt', 'replacement': 'Neu'
        }, follow_redirects=False)
        assert response.status_code == 303
    with SessionLocal() as db:
        assert db.get(AppSetting, 'collection_root').value == r'Y:\Archiv'
        assert db.scalar(select(LearningRule).where(LearningRule.pattern == 'Alt')).replacement == 'Neu'


def test_digital_medium_cannot_be_manually_edited():
    with TestClient(app) as client:
        response = client.post('/episodes/1/media/digital', data={
            'owned': 'on', 'condition': 'Sehr gut'
        })
    assert response.status_code == 400


def test_reference_page_and_preview_are_available():
    raw = b"Serie;Nummer;Titel\nWeb-Test;1;Pilot\n"
    with TestClient(app) as client:
        page = client.get('/reference')
        assert page.status_code == 200
        preview = client.post('/reference/preview', files={
            'upload': ('reference.csv', raw, 'text/csv')
        })
        assert preview.status_code == 200
        assert 'Referenzvorschau' in preview.text


def test_reference_entry_can_be_deleted_without_private_data():
    with SessionLocal() as db:
        reference = ReferenceEpisode(series_name='Delete-Test', episode_number='1',
                                     official_title='Nur Referenz')
        db.add(reference)
        db.commit()
        reference_id = reference.id
        private_count = db.scalar(select(func.count()).select_from(Track)) or 0
    with TestClient(app) as client:
        response = client.post(f'/reference/{reference_id}/delete', follow_redirects=False)
        assert response.status_code == 303
    with SessionLocal() as db:
        assert db.get(ReferenceEpisode, reference_id) is None
        assert (db.scalar(select(func.count()).select_from(Track)) or 0) == private_count


def test_confirmed_merge_preserves_tracks_and_physical_media():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Merge-Safety-Test')
            db.add(series)
            db.flush()
            first = Episode(series_id=series.id, source_key='merge-one', episode_number='001',
                            detected_title='Testfolge Teil 1', confidence=80)
            second = Episode(series_id=series.id, source_key='merge-two', episode_number='001',
                             detected_title='Testfolge Teil 2', confidence=80, heard=True)
            db.add_all([first, second])
            db.flush()
            db.add_all([
                Track(episode_id=first.id, original_path=r'Z:\Merge\one.mp3', filename='one.mp3', extension='mp3'),
                Track(episode_id=second.id, original_path=r'Z:\Merge\two.mp3', filename='two.mp3', extension='mp3'),
                MediaItem(episode_id=second.id, medium='cd', owned=True, condition='Sehr gut'),
            ])
            db.commit()
            series_id, first_id, second_id = series.id, first.id, second.id
        response = client.post(f'/series/{series_id}/merge', data={
            'episode_ids': [first_id, second_id], 'number': '001', 'title': 'Testfolge',
            'return_to': 'duplicates',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['location'] == '/duplicates?merged=1'
    with SessionLocal() as db:
        merged = db.get(Episode, first_id)
        assert merged and merged.heard
        assert db.get(Episode, second_id) is None
        assert db.scalar(select(func.count()).select_from(Track).where(Track.episode_id == first_id)) == 2
        media = db.scalar(select(MediaItem).where(MediaItem.episode_id == first_id,
                                                   MediaItem.medium == 'cd'))
        assert media and media.owned and media.condition == 'Sehr gut'


def test_selected_duplicate_batch_merges_only_chosen_proposal():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Batch-Merge-Test')
            db.add(series)
            db.flush()
            episode_ids = []
            for index in (1, 2):
                episode = Episode(series_id=series.id, source_key=f'batch-{index}',
                                  episode_number='001', detected_title=f'Track {index}', confidence=80)
                db.add(episode)
                db.flush()
                episode_ids.append(episode.id)
                path = rf'Z:\Batch-Merge-Test\001 - Pilot\{index:02d} - Abschnitt.mp3'
                db.add(Track(episode_id=episode.id, original_path=path,
                             filename=f'{index:02d} - Abschnitt.mp3', extension='mp3'))
            db.commit()
            series_id = series.id
        token = '-'.join(map(str, sorted(episode_ids)))
        response = client.post('/duplicates/batch', data={
            'selected': token, 'q': 'Batch-Merge-Test',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'batch_count=1' in response.headers['location']
    with SessionLocal() as db:
        remaining = db.scalars(select(Episode).where(Episode.series_id == series_id)).all()
        assert len(remaining) == 1
        assert db.scalar(select(func.count()).select_from(Track).where(
            Track.episode_id == remaining[0].id)) == 2


def test_ready_series_variants_merge_into_canonical_series():
    with TestClient(app) as client:
        with SessionLocal() as db:
            target_series = Series(name='Variant-Safety-Test')
            source_series = Series(name='Variant-Safety-Test CD Rip')
            db.add_all([target_series, source_series])
            db.flush()
            target_episode = Episode(series_id=target_series.id, source_key='variant-target',
                                     episode_number='001', detected_title='Pilot', confidence=90)
            source_episode = Episode(series_id=source_series.id, source_key='variant-source',
                                     episode_number='001', detected_title='Pilot CD', confidence=90)
            db.add_all([target_episode, source_episode])
            db.flush()
            db.add_all([
                Track(episode_id=target_episode.id, original_path=r'Z:\Variant-Safety-Test\001 - Pilot.mp3',
                      filename='001 - Pilot.mp3', extension='mp3'),
                Track(episode_id=source_episode.id,
                      original_path=r'Z:\Variant-Safety-Test CD Rip\001 - Pilot.mp3',
                      filename='001 - Pilot.mp3', extension='mp3'),
            ])
            db.commit()
            target_id, source_id = target_series.id, source_series.id
        response = client.post('/duplicates/variants/merge', data={
            'target_id': target_id, 'source_id': source_id,
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'merged=1' in response.headers['location']
    with SessionLocal() as db:
        assert db.get(Series, source_id) is None
        episodes = db.scalars(select(Episode).where(Episode.series_id == target_id)).all()
        assert len(episodes) == 1
        assert db.scalar(select(func.count()).select_from(Track).where(
            Track.episode_id == episodes[0].id)) == 2


def test_series_page_handles_mixed_numbered_and_unnumbered_tracks():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Mixed-Track-Sort-Test')
            db.add(series)
            db.flush()
            episode = Episode(series_id=series.id, source_key='mixed-sort', episode_number='001',
                              detected_title='Gemischte Tracks', confidence=90)
            db.add(episode)
            db.flush()
            db.add_all([
                Track(episode_id=episode.id, original_path=r'Z:\Mixed\without.mp3',
                      filename='without.mp3', extension='mp3', track_number=None),
                Track(episode_id=episode.id, original_path=r'Z:\Mixed\01.mp3',
                      filename='01.mp3', extension='mp3', track_number=1),
            ])
            db.commit()
            series_id = series.id
        response = client.get(f'/series/{series_id}')
        assert response.status_code == 200
        assert response.text.index('01.mp3') < response.text.index('without.mp3')
        assert '<details open' not in response.text


def test_series_page_shows_owned_media_badges_without_opening_details():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Visible-Media-Badge-Test')
            db.add(series)
            db.flush()
            episode = Episode(series_id=series.id, source_key='media-badge',
                              episode_number='001', detected_title='Medientest', confidence=90)
            db.add(episode)
            db.flush()
            db.add_all([
                Track(episode_id=episode.id, original_path=r'Z:\Badge\one.mp3',
                      filename='one.mp3', extension='mp3'),
                MediaItem(episode_id=episode.id, medium='mc', owned=True),
                MediaItem(episode_id=episode.id, medium='cd', owned=False),
            ])
            db.commit()
            series_id = series.id
        response = client.get(f'/series/{series_id}')
        assert response.status_code == 200
        assert '>Digital<' in response.text
        assert '>MC vorhanden<' in response.text
        assert '>CD vorhanden<' not in response.text


def test_episode_detail_offers_manual_number_and_title_correction():
    with TestClient(app) as client:
        with SessionLocal() as db:
            series = Series(name='Detail-Correction-Test')
            db.add(series)
            db.flush()
            episode = Episode(series_id=series.id, source_key='wrong-detail', episode_number='001',
                              detected_title='falscher_titel', confidence=25)
            db.add(episode)
            db.commit()
            episode_id = episode.id
        page = client.get(f'/episodes/{episode_id}')
        assert page.status_code == 200
        assert 'Folgennummer und Titel korrigieren' in page.text
        response = client.post(f'/episodes/{episode_id}/edit', data={
            'number': '201', 'title': 'Vom Goldschatz besessen', 'return_to': 'episode',
        }, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['location'] == f'/episodes/{episode_id}?saved=1'
    with SessionLocal() as db:
        corrected = db.get(Episode, episode_id)
        assert corrected.manual_number == '201'
        assert corrected.manual_title == 'Vom Goldschatz besessen'


def test_confirmed_collection_split_moves_only_clear_volume_entries():
    with TestClient(app) as client:
        with SessionLocal() as db:
            source = Series(name='Collection-Split-Test')
            db.add(source)
            db.flush()
            targets = ('Unterserie Alpha', 'Unterserie Beta')
            episode_ids = []
            for index, target_name in enumerate(targets, 1):
                episode = Episode(series_id=source.id, source_key=f'split-{index}',
                                  episode_number=f'{index:03d}', detected_title='Test', confidence=90)
                db.add(episode)
                db.flush()
                episode_ids.append(episode.id)
                path = (rf'Z:\Collection-Split-Test\{target_name} - Ultimative Sammlung Volume 1'
                        rf'\{index:03d} - Test.mp3')
                db.add(Track(episode_id=episode.id, original_path=path,
                             filename=f'{index:03d} - Test.mp3', extension='mp3'))
            db.commit()
            source_id = source.id
        preview = client.get('/duplicates/collections')
        assert preview.status_code == 200
        assert 'Unterserie Alpha' in preview.text
        response = client.post('/duplicates/collections/split', data={
            'source_id': source_id,
        }, follow_redirects=False)
        assert response.status_code == 303
        assert 'split=2' in response.headers['location']
    with SessionLocal() as db:
        assert db.get(Series, source_id) is None
        moved = db.scalars(select(Episode).where(Episode.id.in_(episode_ids))).all()
        assert {episode.series.name for episode in moved} == set(targets)
