import re

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import AppSetting, LearningRule, ReferenceEpisode, Track
from app.preview_store import MAX_UPLOAD_BYTES
from sqlalchemy import func, select


def test_dashboard_is_runnable():
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "Hörspielarchiv" in response.text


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
