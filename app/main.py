from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
from urllib.parse import quote, urlencode
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.orm import Session, selectinload

from .database import Base, SessionLocal, create_database_backup, engine
from .archive_browser import SearchFilters, archive_statistics, search_archive
from .completeness import completeness_by_series
from .auth import (SESSION_COOKIE, SESSION_DAYS, configure_access, cookie_secure,
                   create_session, is_access_configured, verify_credentials,
                   verify_session)
from .duplicate_repair import analyze_duplicate_tracks
from .cover_scan_job import cover_scan_job
from .embedded_covers import refresh_embedded_covers
from .folder_browser import (filter_folder_groups, find_folder_entry,
                             folder_series_detail, folder_series_overview,
                             summarize_folder_groups)
from .importers import (import_directory_listing, preview_directory_listing,
                        refresh_cover_paths)
from .models import (AppSetting, Episode, FolderMediaStatus, ImportRun, LearningRule,
                     MediaItem, ReferenceEpisode, Series, Track)
from .preview_store import preview_store
from .reference_catalog import (compare_catalog, import_reference_catalog,
                                preview_reference_catalog)
from .reanalysis import analyze_existing_collection
from .online_covers import (download_discogs_cover, download_online_cover,
                            search_discogs_covers, search_online_covers)
from .settings import (get_collection_root, is_within_collection,
                       get_discogs_token, resolve_collection_path,
                       set_collection_root, set_discogs_token)
from .series_variants import analyze_series_variants
from .series_collections import analyze_series_collections

BASE_DIR = Path(__file__).resolve().parent
PRIVATE_COVER_DIR = Path(os.getenv(
    'HOERSPIELARCHIV_PRIVATE_COVER_DIR', BASE_DIR.parent / 'private_covers'))
MANUAL_COVER_DIR = (Path(value) if (value := os.getenv(
    'HOERSPIELARCHIV_MANUAL_COVER_DIR')) else None)
MEDIA_TYPES = (('digital', 'Digital / MP3'), ('mc', 'MC'), ('lp', 'LP'), ('cd', 'CD'))
PHYSICAL_MEDIA_TYPES = tuple(item for item in MEDIA_TYPES if item[0] != 'digital')
RULE_TYPES = (('series_name', 'Serienname'), ('episode_title', 'Folgentitel'))

app = FastAPI(title='Hörspielarchiv', version='0.5.0')
app.mount('/static', StaticFiles(directory=BASE_DIR / 'static'), name='static')
templates = Jinja2Templates(directory=BASE_DIR / 'templates')


@app.get('/health')
def health():
    return {'status': 'ok'}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.middleware('http')
async def require_configured_access(request: Request, call_next):
    path = request.url.path
    if path == '/health' or path.startswith('/static/'):
        return await call_next(request)
    with SessionLocal() as db:
        configured = is_access_configured(db)
        authenticated = verify_session(db, request.cookies.get(SESSION_COOKIE))
    if configured and path != '/auth/login' and not authenticated:
        next_path = path if request.method == 'GET' else '/'
        return RedirectResponse(
            f'/auth/login?next_path={quote(next_path)}', status_code=303)
    return await call_next(request)


@app.get('/auth/login', response_class=HTMLResponse)
def login_page(request: Request, next_path: str = '/', db: Session = Depends(get_db)):
    if not is_access_configured(db):
        return RedirectResponse('/auth/setup', status_code=303)
    return templates.TemplateResponse(request, 'login.html', {
        'error': None, 'next_path': _safe_next_path(next_path),
    })


@app.post('/auth/login')
def login(request: Request, username: str = Form(...), password: str = Form(...),
          next_path: str = Form('/'), db: Session = Depends(get_db)):
    target = _safe_next_path(next_path)
    if not verify_credentials(db, username, password):
        return templates.TemplateResponse(request, 'login.html', {
            'error': 'Benutzername oder Passwort ist nicht richtig.',
            'next_path': target,
        }, status_code=401)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        SESSION_COOKIE, create_session(db, username.strip()),
        max_age=SESSION_DAYS * 24 * 60 * 60, httponly=True,
        secure=cookie_secure(), samesite='strict', path='/',
    )
    return response


@app.get('/auth/setup', response_class=HTMLResponse)
def access_setup_page(request: Request, db: Session = Depends(get_db)):
    configured = is_access_configured(db)
    username_setting = db.get(AppSetting, 'auth_username')
    return templates.TemplateResponse(request, 'auth_setup.html', {
        'configured': configured,
        'username': username_setting.value if username_setting else 'admin',
        'error': None,
    })


@app.post('/auth/setup')
def access_setup(request: Request, username: str = Form(...), password: str = Form(...),
                 password_confirm: str = Form(...), db: Session = Depends(get_db)):
    configured = is_access_configured(db)
    error = None
    if password != password_confirm:
        error = 'Die beiden Passwörter stimmen nicht überein.'
    else:
        try:
            username = configure_access(db, username, password)
        except ValueError as exc:
            error = str(exc)
    if error:
        return templates.TemplateResponse(request, 'auth_setup.html', {
            'configured': configured, 'username': username, 'error': error,
        }, status_code=400)
    response = RedirectResponse('/', status_code=303)
    response.set_cookie(
        SESSION_COOKIE, create_session(db, username),
        max_age=SESSION_DAYS * 24 * 60 * 60, httponly=True,
        secure=cookie_secure(), samesite='strict', path='/',
    )
    return response


@app.post('/auth/logout')
def logout():
    response = RedirectResponse('/auth/login', status_code=303)
    response.delete_cookie(SESSION_COOKIE, path='/')
    return response


def _safe_next_path(value: str) -> str:
    return value if value.startswith('/') and not value.startswith('//') else '/'


@app.on_event('startup')
def startup() -> None:
    Base.metadata.create_all(bind=engine)
    episode_columns = {column['name'] for column in inspect(engine).get_columns('episodes')}
    track_columns = {column['name'] for column in inspect(engine).get_columns('tracks')}
    folder_media_columns = {
        column['name'] for column in inspect(engine).get_columns('folder_media_status')
    }
    migrations = {
        'description': 'ALTER TABLE episodes ADD COLUMN description TEXT',
        'description_source': 'ALTER TABLE episodes ADD COLUMN description_source TEXT',
        'heard': 'ALTER TABLE episodes ADD COLUMN heard BOOLEAN NOT NULL DEFAULT 0',
        'favorite': 'ALTER TABLE episodes ADD COLUMN favorite BOOLEAN NOT NULL DEFAULT 0',
        'wishlist': 'ALTER TABLE episodes ADD COLUMN wishlist BOOLEAN NOT NULL DEFAULT 0',
        'personal_notes': 'ALTER TABLE episodes ADD COLUMN personal_notes TEXT',
    }
    with engine.begin() as connection:
        if 'track_title' not in track_columns:
            connection.execute(text('ALTER TABLE tracks ADD COLUMN track_title VARCHAR(500)'))
        if 'part_label' not in track_columns:
            connection.execute(text('ALTER TABLE tracks ADD COLUMN part_label VARCHAR(80)'))
        for name, statement in migrations.items():
            if name not in episode_columns:
                connection.execute(text(statement))
        if 'cover_path' not in folder_media_columns:
            connection.execute(text('ALTER TABLE folder_media_status ADD COLUMN cover_path TEXT'))
        if 'cover_source_url' not in folder_media_columns:
            connection.execute(text(
                'ALTER TABLE folder_media_status ADD COLUMN cover_source_url TEXT'))
        if 'embedded_cover_path' not in folder_media_columns:
            connection.execute(text(
                'ALTER TABLE folder_media_status ADD COLUMN embedded_cover_path TEXT'))
        if 'embedded_cover_source' not in folder_media_columns:
            connection.execute(text(
                'ALTER TABLE folder_media_status ADD COLUMN embedded_cover_source TEXT'))


def _safe_local_cover(path_text: str | None, collection_root: str) -> Path | None:
    if not path_text:
        return None
    if not is_within_collection(path_text, collection_root):
        return None
    if PureWindowsPath(path_text).suffix.casefold() not in {'.jpg', '.jpeg', '.png', '.webp'}:
        return None
    candidate = resolve_collection_path(path_text, collection_root)
    if candidate is None:
        return None
    try:
        return candidate if candidate.is_file() else None
    except OSError:
        return None


def _ensure_media_items(db: Session, episode: Episode) -> dict[str, MediaItem]:
    existing = {item.medium: item for item in episode.media_items}
    for medium, _ in MEDIA_TYPES:
        if medium not in existing:
            item = MediaItem(
                episode_id=episode.id,
                medium=medium,
                owned=(medium == 'digital' and bool(episode.tracks)),
                storage_location=(get_collection_root(db) if medium == 'digital' and episode.tracks else None),
            )
            db.add(item)
            existing[medium] = item
    digital = existing['digital']
    digital.owned = bool(episode.tracks)
    if digital.owned and not digital.storage_location:
        digital.storage_location = get_collection_root(db)
    db.flush()
    return existing


@app.get('/', response_class=HTMLResponse)
def folder_dashboard(request: Request, q: str = '', physical: str = '',
                     db: Session = Depends(get_db)):
    rows = folder_series_overview(db, q)
    physical = physical if physical in {'mc', 'cd', 'lp'} else ''
    physical_stats = {
        'mc': db.scalar(select(func.count()).select_from(FolderMediaStatus).where(
            FolderMediaStatus.mc.is_(True))) or 0,
        'cd': db.scalar(select(func.count()).select_from(FolderMediaStatus).where(
            FolderMediaStatus.cd.is_(True))) or 0,
        'lp': db.scalar(select(func.count()).select_from(FolderMediaStatus).where(
            FolderMediaStatus.lp.is_(True))) or 0,
    }
    if physical:
        medium_column = getattr(FolderMediaStatus, physical)
        matching_roots = {
            PureWindowsPath(path_key).parts[0].casefold()
            for path_key in db.scalars(select(FolderMediaStatus.path_key).where(
                medium_column.is_(True)))
            if PureWindowsPath(path_key).parts
        }
        rows = [row for row in rows if row.name.casefold() in matching_roots]
    return templates.TemplateResponse(request, 'folders.html', {
        'rows': rows, 'q': q, 'collection_root': get_collection_root(db),
        'audio_files': sum(item.audio_files for item in rows),
        'cover_scan': cover_scan_job.status(),
        'physical_stats': physical_stats,
        'physical_filter': physical,
    })


@app.get('/completeness', response_class=HTMLResponse)
def completeness_page(request: Request, q: str = '', db: Session = Depends(get_db)):
    all_rows = folder_series_overview(db)
    statuses = completeness_by_series(db, all_rows)
    term = q.strip().casefold()
    rows = [(row, statuses[row.name]) for row in all_rows
            if not term or term in row.name.casefold()]
    return templates.TemplateResponse(request, 'completeness.html', {
        'rows': rows, 'q': q.strip(),
        'complete_count': sum(item.state == 'complete' for item in statuses.values()),
        'missing_count': sum(item.state == 'missing' for item in statuses.values()),
        'unverified_count': sum(
            item.state in {'unverified', 'unnumbered'} for item in statuses.values()),
    })


@app.post('/folders/embedded-covers/all')
def scan_all_folder_embedded_covers(db: Session = Depends(get_db)):
    series_names = [item.name for item in folder_series_overview(db)]
    started = cover_scan_job.start(series_names, PRIVATE_COVER_DIR)
    return RedirectResponse(
        f'/?id3_scan={"started" if started else "running"}', status_code=303)


@app.get('/folders/embedded-covers/status')
def all_folder_embedded_covers_status():
    return cover_scan_job.status()


@app.get('/folders/series', response_class=HTMLResponse)
def folder_series_page(name: str, request: Request, q: str = '', cover: str = '',
                       medium: str = '', open_group: str = '',
                       db: Session = Depends(get_db)):
    all_groups = folder_series_detail(db, name)
    if not all_groups:
        return HTMLResponse('Serienordner nicht gefunden', status_code=404)
    cover = cover if cover in {'', 'missing', 'present', 'individual_missing'} else ''
    medium = medium if medium in {
        '', 'digital', 'mc', 'lp', 'cd', 'missing_mc', 'missing_lp', 'missing_cd'
    } else ''
    groups = filter_folder_groups(all_groups, q, cover, medium)
    shown_entries = sum(len(group.entries) for group in groups)
    return templates.TemplateResponse(request, 'folder_series.html', {
        'series_name': name, 'groups': groups,
        'audio_files': sum(item.audio_files for item in all_groups),
        'summary': summarize_folder_groups(all_groups),
        'q': q.strip(), 'cover_filter': cover, 'medium_filter': medium,
        'shown_entries': shown_entries,
        'open_group': open_group,
        'saved': request.query_params.get('saved'),
        'updated': request.query_params.get('updated'),
        'id3_covers': request.query_params.get('id3_covers'),
    })


@app.post('/folders/media')
def save_folder_media(name: str = Form(...), path_key: str = Form(...),
                      mc: str | None = Form(None), lp: str | None = Form(None),
                      cd: str | None = Form(None), return_q: str = Form(''),
                      return_cover: str = Form(''), return_medium: str = Form(''),
                      open_group: str = Form(''), anchor: str = Form(''),
                      db: Session = Depends(get_db)):
    valid_keys = {
        entry.path_key for group in folder_series_detail(db, name)
        for entry in group.entries.values()
    }
    if path_key not in valid_keys:
        return HTMLResponse('Ordnerzuordnung nicht gefunden', status_code=404)
    status = db.get(FolderMediaStatus, path_key)
    if status is None:
        status = FolderMediaStatus(path_key=path_key)
        db.add(status)
    status.mc = mc is not None
    status.lp = lp is not None
    status.cd = cd is not None
    db.commit()
    parameters = urlencode({
        'name': name, 'q': return_q, 'cover': return_cover,
        'medium': return_medium, 'open_group': open_group, 'saved': '1',
    })
    fragment = f'#{quote(anchor)}' if anchor else ''
    return RedirectResponse(f'/folders/series?{parameters}{fragment}', status_code=303)


@app.post('/folders/media/bulk')
def save_folder_media_bulk(name: str = Form(...), path_keys: list[str] = Form(...),
                           mc: str | None = Form(None), lp: str | None = Form(None),
                           cd: str | None = Form(None), return_q: str = Form(''),
                           return_cover: str = Form(''), return_medium: str = Form(''),
                           db: Session = Depends(get_db)):
    selected_media = {'mc': mc is not None, 'lp': lp is not None, 'cd': cd is not None}
    if not any(selected_media.values()):
        return HTMLResponse('Bitte mindestens ein Medium auswählen.', status_code=400)
    valid_keys = {
        entry.path_key for group in folder_series_detail(db, name)
        for entry in group.entries.values()
    }
    requested_keys = set(path_keys)
    if not requested_keys or not requested_keys.issubset(valid_keys):
        return HTMLResponse('Ordnerzuordnung nicht gefunden', status_code=404)
    for path_key in requested_keys:
        status = db.get(FolderMediaStatus, path_key)
        if status is None:
            status = FolderMediaStatus(path_key=path_key)
            db.add(status)
        for medium_name, selected in selected_media.items():
            if selected:
                setattr(status, medium_name, True)
    db.commit()
    parameters = urlencode({
        'name': name, 'q': return_q, 'cover': return_cover,
        'medium': return_medium, 'saved': 'bulk', 'updated': len(requested_keys),
    })
    return RedirectResponse(f'/folders/series?{parameters}', status_code=303)


@app.post('/folders/media/range')
def save_folder_media_range(name: str = Form(...), episode_from: int = Form(...),
                            episode_to: int = Form(...),
                            mc: str | None = Form(None), lp: str | None = Form(None),
                            cd: str | None = Form(None), db: Session = Depends(get_db)):
    if episode_from < 0 or episode_to < episode_from or episode_to > 9999:
        return HTMLResponse('Bitte einen gültigen Folgenbereich eingeben.', status_code=400)
    selected_media = {'mc': mc is not None, 'lp': lp is not None, 'cd': cd is not None}
    if not any(selected_media.values()):
        return HTMLResponse('Bitte mindestens ein Medium auswählen.', status_code=400)
    entries = [
        entry for group in folder_series_detail(db, name)
        for entry in group.entries.values()
        if entry.episode_number and entry.episode_number.strip().isdigit()
        and episode_from <= int(entry.episode_number) <= episode_to
    ]
    if not entries:
        return HTMLResponse('Keine Folgen in diesem Nummernbereich gefunden.', status_code=404)
    for entry in entries:
        status = db.get(FolderMediaStatus, entry.path_key)
        if status is None:
            status = FolderMediaStatus(path_key=entry.path_key)
            db.add(status)
        for medium_name, selected in selected_media.items():
            if selected:
                setattr(status, medium_name, True)
    db.commit()
    parameters = urlencode({
        'name': name, 'saved': 'range', 'updated': len(entries),
    })
    return RedirectResponse(f'/folders/series?{parameters}', status_code=303)


@app.get('/folders/cover-search', response_class=HTMLResponse)
def folder_cover_search(name: str, path_key: str, request: Request, q: str = '',
                        db: Session = Depends(get_db)):
    entry = find_folder_entry(db, name, path_key)
    if entry is None:
        return HTMLResponse('Hörspielordner nicht gefunden', status_code=404)
    query = q.strip() or f'{name} {entry.name}'
    suggestions = []
    error = None
    discogs_token = get_discogs_token(db)
    provider = 'MusicBrainz'
    try:
        if discogs_token:
            suggestions = search_discogs_covers(query, discogs_token)
            provider = 'Discogs'
        if not suggestions:
            suggestions = search_online_covers(query)
            provider = 'MusicBrainz'
    except Exception:
        error = 'Die Online-Coversuche ist derzeit nicht erreichbar.'
    return templates.TemplateResponse(request, 'folder_cover_search.html', {
        'series_name': name, 'entry': entry, 'query': query,
        'suggestions': suggestions, 'error': error, 'provider': provider,
        'discogs_configured': bool(discogs_token),
        'token_saved': request.query_params.get('token_saved'),
    })


@app.post('/settings/discogs-token')
def save_discogs_token(token: str = Form(...), return_name: str = Form(''),
                       return_path_key: str = Form(''), db: Session = Depends(get_db)):
    try:
        set_discogs_token(db, token)
    except ValueError as error:
        return HTMLResponse(str(error), status_code=400)
    if return_name and return_path_key:
        return RedirectResponse(
            f'/folders/cover-search?name={quote(return_name)}'
            f'&path_key={quote(return_path_key)}&token_saved=1', status_code=303)
    return RedirectResponse('/import?discogs_saved=1', status_code=303)


@app.post('/folders/cover-use')
def use_online_folder_cover(name: str = Form(...), path_key: str = Form(...),
                            provider: str = Form(...), release_id: str = Form(...),
                            db: Session = Depends(get_db)):
    entry = find_folder_entry(db, name, path_key)
    if entry is None:
        return HTMLResponse('Hörspielordner nicht gefunden', status_code=404)
    if provider == 'discogs':
        token = get_discogs_token(db)
        if not token or not release_id.isdigit():
            return HTMLResponse('Ungültige Discogs-Coverauswahl', status_code=400)
        safe_release_id = str(int(release_id))
        expected_source = f'https://www.discogs.com/release/{safe_release_id}'
    elif provider == 'musicbrainz':
        try:
            safe_release_id = str(UUID(release_id))
        except ValueError:
            return HTMLResponse('Ungültige Coverauswahl', status_code=400)
        expected_source = f'https://musicbrainz.org/release/{safe_release_id}'
    else:
        return HTMLResponse('Unbekannte Coverquelle', status_code=400)
    collection_root = get_collection_root(db)
    if MANUAL_COVER_DIR:
        target = MANUAL_COVER_DIR
        target.mkdir(parents=True, exist_ok=True)
    else:
        target = (resolve_collection_path(entry.target_directory, collection_root)
                  if entry.target_directory else None)
        if target is None:
            return HTMLResponse('Zielordner nicht gefunden', status_code=404)
        if target.suffix.casefold() in {'.mp3', '.m4a', '.ogg', '.flac', '.wav'}:
            target = target.parent
        if not target.is_dir():
            return HTMLResponse('Zielordner nicht gefunden', status_code=404)
    try:
        data = (download_discogs_cover(int(safe_release_id), token)
                if provider == 'discogs' else download_online_cover(safe_release_id))
    except Exception:
        return HTMLResponse('Das ausgewählte Cover konnte nicht geladen werden.', status_code=502)
    prefix = (sha256(path_key.encode('utf-8')).hexdigest()[:16] + '-'
              if MANUAL_COVER_DIR else 'cover-')
    cover_path = target / f'{prefix}{provider}-{safe_release_id}.jpg'
    cover_path.write_bytes(data)
    status = db.get(FolderMediaStatus, path_key)
    if status is None:
        status = FolderMediaStatus(path_key=path_key)
        db.add(status)
    status.cover_path = str(cover_path)
    status.cover_source_url = expected_source
    db.commit()
    return RedirectResponse(
        f'/folders/series?name={quote(name)}&saved=cover', status_code=303)


@app.get('/folders/cover')
def folder_cover(path_key: str, db: Session = Depends(get_db)):
    status = db.get(FolderMediaStatus, path_key)
    cover = _safe_private_cover(
        status.cover_path if status and MANUAL_COVER_DIR else None, MANUAL_COVER_DIR)
    if not cover:
        cover = _safe_local_cover(
            status.cover_path if status else None, get_collection_root(db))
    if cover:
        return FileResponse(cover)
    embedded = _safe_private_cover(
        status.embedded_cover_path if status else None, PRIVATE_COVER_DIR)
    if embedded:
        return FileResponse(embedded)
    return HTMLResponse(status_code=404)


def _safe_private_cover(path_text: str | None, cache_root: Path | None) -> Path | None:
    if not path_text or cache_root is None:
        return None
    candidate = Path(path_text)
    try:
        resolved = candidate.resolve()
        root = cache_root.resolve()
        if resolved.suffix.casefold() not in {'.jpg', '.jpeg', '.png', '.webp'}:
            return None
        if resolved != root and root not in resolved.parents:
            legacy_name = PureWindowsPath(path_text).name
            resolved = (root / legacy_name).resolve()
            if root not in resolved.parents:
                return None
        return resolved if resolved.is_file() else None
    except OSError:
        return None


@app.post('/folders/embedded-covers')
def scan_folder_embedded_covers(name: str = Form(...), db: Session = Depends(get_db)):
    if not folder_series_detail(db, name):
        return HTMLResponse('Serienordner nicht gefunden', status_code=404)
    found = refresh_embedded_covers(db, name, PRIVATE_COVER_DIR)
    return RedirectResponse(
        f'/folders/series?name={quote(name)}&id3_covers={found}', status_code=303)


@app.get('/catalog', response_class=HTMLResponse)
def dashboard(request: Request, q: str = '', db: Session = Depends(get_db)):
    stats = {
        'series': db.scalar(select(func.count()).select_from(Series)) or 0,
        'episodes': db.scalar(select(func.count()).select_from(Episode)) or 0,
        'tracks': db.scalar(select(func.count()).select_from(Track)) or 0,
        'review': db.scalar(select(func.count()).select_from(Episode).where(Episode.recognition_status == 'review')) or 0,
    }
    query = select(Series, func.count(Episode.id).label('episode_count')).outerjoin(Episode).group_by(Series.id)
    if q.strip():
        term = f'%{q.strip()}%'
        matches = select(Episode.series_id).where(or_(Episode.detected_title.ilike(term), Episode.manual_title.ilike(term)))
        query = query.where(or_(Series.name.ilike(term), Series.id.in_(matches)))
    rows = db.execute(query.order_by(Series.name.collate('NOCASE'))).all()
    return templates.TemplateResponse(request, 'dashboard.html', {'stats': stats, 'rows': rows, 'q': q, 'collection_root': get_collection_root(db)})


@app.get('/search', response_class=HTMLResponse)
def archive_search(request: Request, q: str = '', heard: str = '', favorite: str = '',
                   wishlist: str = '', medium: str = '', status: str = '',
                   sort: str = 'series', page: int = 1, db: Session = Depends(get_db)):
    result = search_archive(db, SearchFilters(
        q=q, heard=heard, favorite=favorite, wishlist=wishlist,
        medium=medium, status=status, sort=sort, page=page,
    ))
    return templates.TemplateResponse(request, 'search.html', {'result': result})


@app.get('/statistics', response_class=HTMLResponse)
def statistics_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, 'statistics.html', {
        'statistics': archive_statistics(db),
    })


@app.get('/series/{series_id}', response_class=HTMLResponse)
def series_detail(series_id: int, request: Request, db: Session = Depends(get_db)):
    series = db.scalar(select(Series).where(Series.id == series_id).options(
        selectinload(Series.episodes).selectinload(Episode.tracks),
        selectinload(Series.episodes).selectinload(Episode.media_items)))
    if not series:
        return HTMLResponse('Serie nicht gefunden', status_code=404)
    episodes = sorted(series.episodes, key=lambda e: (e.display_number or '99999', e.display_title.casefold()))
    return templates.TemplateResponse(request, 'series.html', {'series': series, 'episodes': episodes})


@app.get('/episodes/{episode_id}', response_class=HTMLResponse)
def episode_detail(episode_id: int, request: Request, db: Session = Depends(get_db)):
    episode = db.scalar(
        select(Episode).where(Episode.id == episode_id)
        .options(selectinload(Episode.series), selectinload(Episode.tracks), selectinload(Episode.media_items))
    )
    if not episode:
        return HTMLResponse('Folge nicht gefunden', status_code=404)
    media = _ensure_media_items(db, episode)
    db.commit()
    return templates.TemplateResponse(request, 'episode.html', {
        'episode': episode,
        'media_types': MEDIA_TYPES,
        'physical_media_types': PHYSICAL_MEDIA_TYPES,
        'media': media,
        'saved': request.query_params.get('saved'),
    })


@app.post('/episodes/{episode_id}/collection')
def save_collection(
    episode_id: int,
    request: Request,
    heard: str | None = Form(None),
    favorite: str | None = Form(None),
    wishlist: str | None = Form(None),
    personal_notes: str = Form(''),
    description: str = Form(''),
    description_source: str = Form(''),
    db: Session = Depends(get_db),
):
    episode = db.scalar(select(Episode).where(Episode.id == episode_id).options(selectinload(Episode.tracks), selectinload(Episode.media_items)))
    if not episode:
        return HTMLResponse('Folge nicht gefunden', status_code=404)
    episode.heard = heard == 'on'
    episode.favorite = favorite == 'on'
    episode.wishlist = wishlist == 'on'
    episode.personal_notes = personal_notes.strip() or None
    episode.description = description.strip() or None
    episode.description_source = description_source.strip() or None
    media = _ensure_media_items(db, episode)
    form = request._form if hasattr(request, '_form') else None
    # FastAPI hat die expliziten Felder bereits geparst; übrige Medienfelder lesen wir asynchron nicht hier.
    db.commit()
    return RedirectResponse(f'/episodes/{episode_id}?saved=1', status_code=303)


@app.post('/episodes/{episode_id}/media/{medium}')
def save_medium(
    episode_id: int,
    medium: str,
    owned: str | None = Form(None),
    condition: str = Form(''),
    edition: str = Form(''),
    storage_location: str = Form(''),
    notes: str = Form(''),
    db: Session = Depends(get_db),
):
    valid = {key for key, _ in PHYSICAL_MEDIA_TYPES}
    if medium not in valid:
        return HTMLResponse('Unbekanntes Medium', status_code=400)
    episode = db.scalar(select(Episode).where(Episode.id == episode_id).options(selectinload(Episode.tracks), selectinload(Episode.media_items)))
    if not episode:
        return HTMLResponse('Folge nicht gefunden', status_code=404)
    item = _ensure_media_items(db, episode)[medium]
    item.owned = owned == 'on'
    item.condition = condition.strip() or None
    item.edition = edition.strip() or None
    item.storage_location = storage_location.strip() or None
    item.notes = notes.strip() or None
    db.commit()
    return RedirectResponse(f'/episodes/{episode_id}?saved=1#{medium}', status_code=303)


@app.get('/review', response_class=HTMLResponse)
def review_page(request: Request, q: str = '', page: int = 1,
                db: Session = Depends(get_db)):
    query = select(Episode).join(Series).where(Episode.recognition_status == 'review')
    if q.strip():
        term = f'%{q.strip()}%'
        query = query.where(or_(Series.name.ilike(term), Episode.detected_title.ilike(term)))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    pages = max(1, (total + 99) // 100)
    page = min(max(1, page), pages)
    episodes = db.scalars(query.options(
        selectinload(Episode.series), selectinload(Episode.tracks))
        .order_by(Series.name.collate('NOCASE'), Episode.detected_title.collate('NOCASE'))
        .offset((page - 1) * 100).limit(100)).all()
    return templates.TemplateResponse(request, 'review.html', {
        'episodes': episodes, 'q': q, 'page': page, 'pages': pages, 'total': total,
    })


@app.get('/series/{series_id}/cover')
def series_cover(series_id: int, db: Session = Depends(get_db)):
    series = db.get(Series, series_id)
    cover = _safe_local_cover(series.cover_path if series else None, get_collection_root(db))
    return FileResponse(cover) if cover else RedirectResponse('/static/cover-placeholder.svg', status_code=307)


@app.get('/episodes/{episode_id}/cover')
def episode_cover(episode_id: int, db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    collection_root = get_collection_root(db)
    cover = _safe_local_cover(episode.cover_path if episode else None, collection_root)
    if not cover and episode:
        cover = _safe_local_cover(episode.series.cover_path, collection_root)
    return FileResponse(cover) if cover else RedirectResponse('/static/cover-placeholder.svg', status_code=307)


@app.post('/episodes/{episode_id}/edit')
def edit_episode(episode_id: int, number: str = Form(''), title: str = Form(''),
                 return_to: str = Form(''), db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    if not episode:
        return HTMLResponse('Folge nicht gefunden', status_code=404)
    episode.manual_number = number.strip() or None
    episode.manual_title = title.strip() or None
    episode.recognition_status = 'corrected' if (episode.manual_number or episode.manual_title) else ('recognized' if episode.confidence >= 70 else 'review')
    series_id = episode.series_id
    db.commit()
    if return_to == 'episode':
        return RedirectResponse(f'/episodes/{episode_id}?saved=1', status_code=303)
    return RedirectResponse(f'/series/{series_id}#episode-{episode_id}', status_code=303)


def _merge_episode_group(db: Session, episodes: list[Episode], number: str,
                         title: str, preferred_target_id: int | None = None) -> Episode:
    episodes.sort(key=lambda item: (item.id != preferred_target_id, item.id)
                  if preferred_target_id is not None else (False, item.id))
    target = episodes[0]
    target.source_key = f'manual:{uuid4()}'
    target.manual_number = number.strip() or target.display_number
    target.manual_title = title.strip() or target.display_title
    target.recognition_status = 'corrected'
    target.confidence = 100
    for source in episodes[1:]:
        for track in list(source.tracks):
            track.episode = target
        target.cover_path = target.cover_path or source.cover_path
        target.description = target.description or source.description
        target.description_source = target.description_source or source.description_source
        target.personal_notes = target.personal_notes or source.personal_notes
        target.heard = target.heard or source.heard
        target.favorite = target.favorite or source.favorite
        target.wishlist = target.wishlist or source.wishlist
        target_media = {item.medium: item for item in target.media_items}
        for source_item in list(source.media_items):
            existing_item = target_media.get(source_item.medium)
            if existing_item is None:
                source_item.episode = target
                target_media[source_item.medium] = source_item
                continue
            existing_item.owned = existing_item.owned or source_item.owned
            existing_item.condition = existing_item.condition or source_item.condition
            existing_item.edition = existing_item.edition or source_item.edition
            existing_item.storage_location = existing_item.storage_location or source_item.storage_location
            if source_item.notes and source_item.notes not in (existing_item.notes or ''):
                existing_item.notes = '\n'.join(filter(None, [existing_item.notes, source_item.notes]))
        db.delete(source)
    return target


@app.post('/series/{series_id}/merge')
def merge_episodes(series_id: int, episode_ids: list[int] = Form(...), number: str = Form(''),
                   title: str = Form(''), return_to: str = Form(''),
                   db: Session = Depends(get_db)):
    episodes = list(db.scalars(select(Episode).where(
        Episode.series_id == series_id, Episode.id.in_(episode_ids)).options(
        selectinload(Episode.tracks), selectinload(Episode.media_items))).all())
    if len(episodes) < 2:
        return RedirectResponse(f'/series/{series_id}?merge_error=1', status_code=303)
    target = _merge_episode_group(db, episodes, number, title)
    db.commit()
    if return_to == 'duplicates':
        return RedirectResponse('/duplicates?merged=1', status_code=303)
    return RedirectResponse(f'/series/{series_id}#episode-{target.id}', status_code=303)


@app.get('/duplicates', response_class=HTMLResponse)
def duplicate_page(request: Request, q: str = '', db: Session = Depends(get_db)):
    analysis = analyze_duplicate_tracks(db, series_query=q)
    return templates.TemplateResponse(request, 'duplicates.html', {
        'analysis': analysis, 'merged': request.query_params.get('merged'), 'q': q,
        'batch_count': request.query_params.get('batch_count'),
        'backup': request.query_params.get('backup'),
    })


@app.get('/reanalysis', response_class=HTMLResponse)
def reanalysis_page(request: Request, q: str = '', db: Session = Depends(get_db)):
    summaries = analyze_existing_collection(db)
    if q.strip():
        summaries = [item for item in summaries
                     if q.strip().casefold() in item.series_name.casefold()]
    return templates.TemplateResponse(request, 'reanalysis.html', {
        'summaries': summaries, 'q': q,
        'processed': request.query_params.get('processed'),
        'updated': request.query_params.get('updated'),
        'backup': request.query_params.get('backup'),
        'renamed': request.query_params.get('renamed'),
    })


@app.post('/reanalysis/apply')
def apply_reanalysis(series_id: int = Form(...), db: Session = Depends(get_db)):
    summary = next((item for item in analyze_existing_collection(db)
                    if item.series_id == series_id), None)
    if summary is None:
        return HTMLResponse('Keine sichere Neuanalyse für diese Serie gefunden.', status_code=404)
    backup_path = create_database_backup('vor-bestands-neuanalyse')
    processed = 0
    updated = 0
    try:
        for proposal in [*summary.safe_proposals, *summary.edition_proposals]:
            episodes = list(db.scalars(select(Episode).where(
                Episode.series_id == series_id,
                Episode.id.in_(proposal.episode_ids)).options(
                selectinload(Episode.tracks), selectinload(Episode.media_items))).all())
            if len(episodes) != len(proposal.episode_ids):
                continue
            _merge_episode_group(db, episodes, proposal.episode_number or '',
                                 proposal.episode_title)
            processed += 1
        for proposal in summary.metadata_proposals:
            episode = db.get(Episode, proposal.episode_id)
            if episode is None or episode.manual_number or episode.manual_title:
                continue
            episode.episode_number = proposal.episode_number
            episode.detected_title = proposal.episode_title
            episode.confidence = proposal.confidence
            episode.recognition_status = 'recognized'
            updated += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    backup_name = backup_path.name if backup_path else 'Testdatenbank'
    return RedirectResponse(
        f'/reanalysis?processed={processed}&updated={updated}&backup={backup_name}', status_code=303)


@app.post('/series/{series_id}/rename')
def rename_series(series_id: int, name: str = Form(...), return_to: str = Form(''),
                  db: Session = Depends(get_db)):
    series = db.get(Series, series_id)
    new_name = ' '.join(name.split()).strip()
    if series is None:
        return HTMLResponse('Serie nicht gefunden', status_code=404)
    if not new_name or len(new_name) > 255:
        return HTMLResponse('Bitte einen gültigen Seriennamen angeben.', status_code=400)
    collision = db.scalar(select(Series.id).where(
        func.lower(Series.name) == new_name.casefold(), Series.id != series_id))
    if collision:
        return HTMLResponse('Eine andere Serie verwendet diesen Namen bereits.', status_code=409)
    create_database_backup('vor-serien-umbenennung')
    series.name = new_name
    db.commit()
    if return_to == 'reanalysis':
        return RedirectResponse('/reanalysis?renamed=1', status_code=303)
    return RedirectResponse(f'/series/{series_id}', status_code=303)


@app.post('/duplicates/batch')
def merge_duplicate_batch(selected: list[str] = Form(...), q: str = Form(''),
                          db: Session = Depends(get_db)):
    analysis = analyze_duplicate_tracks(db, series_query=q)
    proposals = {'-'.join(map(str, item.episode_ids)): item for item in analysis.proposals}
    chosen = [proposals[token] for token in dict.fromkeys(selected) if token in proposals]
    if not chosen or len(chosen) > 200:
        return HTMLResponse('Ungültige oder leere Stapelauswahl', status_code=400)
    backup_path = create_database_backup('vor-dubletten-stapel')
    merged_count = 0
    try:
        for proposal in chosen:
            episodes = list(db.scalars(select(Episode).where(
                Episode.series_id == proposal.series_id,
                Episode.id.in_(proposal.episode_ids)).options(
                selectinload(Episode.tracks), selectinload(Episode.media_items))).all())
            if len(episodes) != len(proposal.episode_ids):
                continue
            _merge_episode_group(db, episodes, proposal.episode_number or '',
                                 proposal.episode_title)
            merged_count += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    backup_name = backup_path.name if backup_path else 'Testdatenbank'
    return RedirectResponse(
        f'/duplicates?q={q}&batch_count={merged_count}&backup={backup_name}', status_code=303)


@app.get('/duplicates/variants', response_class=HTMLResponse)
def series_variants_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, 'series_variants.html', {
        'proposals': analyze_series_variants(db),
        'merged': request.query_params.get('merged'),
        'backup': request.query_params.get('backup'),
    })


@app.post('/duplicates/variants/merge')
def merge_series_variant(target_id: int = Form(...), source_id: int = Form(...),
                         db: Session = Depends(get_db)):
    proposal = next((item for item in analyze_series_variants(db)
                     if item.target_id == target_id and item.source_id == source_id), None)
    if proposal is None:
        return HTMLResponse('Serienvariante nicht gefunden', status_code=404)
    if not proposal.ready:
        return HTMLResponse('Zuerst die eindeutigen Mehrtrack-Gruppen beider Serien bereinigen.',
                            status_code=409)
    target_series = db.get(Series, target_id)
    source_series = db.get(Series, source_id)
    if target_series is None or source_series is None:
        return HTMLResponse('Serienvariante nicht gefunden', status_code=404)
    backup_path = create_database_backup('vor-serienvarianten-merge')
    target_episodes = list(db.scalars(select(Episode).where(
        Episode.series_id == target_id).options(
        selectinload(Episode.tracks), selectinload(Episode.media_items))).all())
    source_episodes = list(db.scalars(select(Episode).where(
        Episode.series_id == source_id).options(
        selectinload(Episode.tracks), selectinload(Episode.media_items))).all())
    by_number = {(item.display_number or '').lstrip('0'): item for item in target_episodes
                 if item.display_number}
    for source_episode in source_episodes:
        number_key = (source_episode.display_number or '').lstrip('0')
        target_episode = by_number.get(number_key) if number_key else None
        if target_episode:
            _merge_episode_group(db, [target_episode, source_episode],
                                 target_episode.display_number or source_episode.display_number or '',
                                 target_episode.display_title,
                                 preferred_target_id=target_episode.id)
        else:
            collision = db.scalar(select(Episode.id).where(
                Episode.series_id == target_id,
                Episode.source_key == source_episode.source_key))
            if collision:
                source_episode.source_key = f'manual:{uuid4()}'
            source_episode.series_id = target_id
            if number_key:
                by_number[number_key] = source_episode
    db.delete(source_series)
    db.commit()
    backup_name = backup_path.name if backup_path else 'Testdatenbank'
    return RedirectResponse(
        f'/duplicates/variants?merged=1&backup={backup_name}', status_code=303)


@app.get('/duplicates/collections', response_class=HTMLResponse)
def series_collections_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, 'series_collections.html', {
        'proposals': analyze_series_collections(db),
        'split': request.query_params.get('split'),
        'created': request.query_params.get('created'),
        'backup': request.query_params.get('backup'),
    })


@app.post('/duplicates/collections/split')
def split_series_collection(source_id: int = Form(...), db: Session = Depends(get_db)):
    proposal = next((item for item in analyze_series_collections(db)
                     if item.source_id == source_id), None)
    if proposal is None:
        return HTMLResponse('Sammelserie nicht gefunden oder nicht mehr eindeutig.', status_code=404)
    backup_path = create_database_backup('vor-sammelserien-aufteilung')
    moved = 0
    created = 0
    for group in proposal.groups:
        target = db.scalar(select(Series).where(
            func.lower(Series.name) == group.target_name.casefold()))
        if target is None:
            source = db.get(Series, source_id)
            target = Series(
                name=group.target_name,
                publisher=source.publisher if source else None,
                year_text=source.year_text if source else None,
            )
            db.add(target)
            db.flush()
            created += 1
        episodes = db.scalars(select(Episode).where(
            Episode.series_id == source_id,
            Episode.id.in_(group.episode_ids))).all()
        for episode in episodes:
            collision = db.scalar(select(Episode.id).where(
                Episode.series_id == target.id,
                Episode.source_key == episode.source_key))
            if collision:
                episode.source_key = f'manual:{uuid4()}'
            episode.series_id = target.id
            moved += 1
    db.flush()
    remaining = db.scalar(select(func.count()).select_from(Episode).where(
        Episode.series_id == source_id)) or 0
    if remaining == 0:
        source = db.get(Series, source_id)
        if source:
            db.delete(source)
    db.commit()
    backup_name = backup_path.name if backup_path else 'Testdatenbank'
    return RedirectResponse(
        f'/duplicates/collections?split={moved}&created={created}&backup={backup_name}',
        status_code=303,
    )


@app.get('/import', response_class=HTMLResponse)
def import_form(request: Request, db: Session = Depends(get_db)):
    runs = db.scalars(select(ImportRun).order_by(ImportRun.created_at.desc()).limit(10)).all()
    return templates.TemplateResponse(request, 'import.html', {
        'collection_root': get_collection_root(db), 'runs': runs,
        'error': request.query_params.get('error'),
    })


@app.post('/import')
async def import_file(request: Request, upload: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = await upload.read()
    try:
        token = preview_store.put(raw, upload.filename)
    except ValueError as error:
        runs = db.scalars(select(ImportRun).order_by(ImportRun.created_at.desc()).limit(10)).all()
        return templates.TemplateResponse(request, 'import.html', {
            'collection_root': get_collection_root(db), 'runs': runs, 'error': str(error),
        }, status_code=400)
    preview = preview_directory_listing(db, raw)
    return templates.TemplateResponse(request, 'import_preview.html', {'preview': preview, 'token': token})


@app.post('/import/confirm')
def confirm_import(token: str = Form(...), db: Session = Depends(get_db)):
    pending = preview_store.pop(token)
    if pending is None:
        return RedirectResponse('/import?error=Vorschau+abgelaufen.+Bitte+Datei+erneut+auswaehlen.', status_code=303)
    result = import_directory_listing(db, pending.raw, pending.filename)
    return RedirectResponse(f'/?imported={result.imported}&skipped={result.skipped}&episodes={result.episode_count}&covers={result.cover_count}&encoding={result.encoding}', status_code=303)


@app.post('/import/cancel')
def cancel_import(token: str = Form(...)):
    preview_store.discard(token)
    return RedirectResponse('/import', status_code=303)


@app.post('/covers/refresh')
def refresh_covers(db: Session = Depends(get_db)):
    result = refresh_cover_paths(db, get_collection_root(db))
    return RedirectResponse(f'/?covers_refreshed={result}', status_code=303)


@app.post('/settings/collection-root')
def save_collection_root(collection_root: str = Form(...), db: Session = Depends(get_db)):
    try:
        set_collection_root(db, collection_root)
    except ValueError:
        return RedirectResponse('/import?error=Bitte+einen+absoluten+Windows-Pfad+angeben.', status_code=303)
    return RedirectResponse('/import?root_saved=1', status_code=303)


@app.get('/rules', response_class=HTMLResponse)
def rules_page(request: Request, db: Session = Depends(get_db)):
    rules = db.scalars(select(LearningRule).order_by(LearningRule.rule_type,
                                                      LearningRule.pattern.collate('NOCASE'))).all()
    return templates.TemplateResponse(request, 'rules.html', {
        'rules': rules, 'rule_types': RULE_TYPES, 'rule_type_labels': dict(RULE_TYPES),
        'saved': request.query_params.get('saved'),
    })


@app.post('/rules')
def create_rule(rule_type: str = Form(...), pattern: str = Form(...),
                replacement: str = Form(...), db: Session = Depends(get_db)):
    if rule_type not in {key for key, _ in RULE_TYPES} or not pattern.strip() or not replacement.strip():
        return HTMLResponse('Ungültige Lernregel', status_code=400)
    existing = db.scalar(select(LearningRule).where(
        LearningRule.rule_type == rule_type, LearningRule.pattern == pattern.strip()))
    if existing:
        existing.replacement = replacement.strip()
        existing.enabled = True
    else:
        db.add(LearningRule(rule_type=rule_type, pattern=pattern.strip(),
                            replacement=replacement.strip()))
    db.commit()
    return RedirectResponse('/rules?saved=1', status_code=303)


@app.post('/rules/{rule_id}/toggle')
def toggle_rule(rule_id: int, db: Session = Depends(get_db)):
    rule = db.get(LearningRule, rule_id)
    if not rule:
        return HTMLResponse('Lernregel nicht gefunden', status_code=404)
    rule.enabled = not rule.enabled
    db.commit()
    return RedirectResponse('/rules', status_code=303)


@app.post('/rules/{rule_id}/delete')
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    rule = db.get(LearningRule, rule_id)
    if not rule:
        return HTMLResponse('Lernregel nicht gefunden', status_code=404)
    db.delete(rule)
    db.commit()
    return RedirectResponse('/rules', status_code=303)


@app.get('/reference', response_class=HTMLResponse)
def reference_page(request: Request, db: Session = Depends(get_db)):
    comparison = compare_catalog(db)
    references = db.scalars(select(ReferenceEpisode).order_by(
        ReferenceEpisode.series_name.collate('NOCASE'),
        ReferenceEpisode.episode_number, ReferenceEpisode.official_title)).all()
    return templates.TemplateResponse(request, 'reference.html', {
        'comparison': comparison,
        'references': references,
        'imported': request.query_params.get('imported'),
        'skipped': request.query_params.get('skipped'),
        'error': request.query_params.get('error'),
    })


@app.post('/reference/preview', response_class=HTMLResponse)
async def reference_preview(request: Request, upload: UploadFile = File(...),
                            db: Session = Depends(get_db)):
    raw = await upload.read()
    try:
        token = preview_store.put(raw, upload.filename)
        preview = preview_reference_catalog(db, raw)
    except ValueError as error:
        return templates.TemplateResponse(request, 'reference.html', {
            'comparison': compare_catalog(db), 'error': str(error),
            'imported': None, 'skipped': None,
        }, status_code=400)
    return templates.TemplateResponse(request, 'reference_preview.html', {
        'preview': preview, 'token': token,
    })


@app.post('/reference/confirm')
def reference_confirm(token: str = Form(...), db: Session = Depends(get_db)):
    pending = preview_store.pop(token)
    if pending is None:
        return RedirectResponse('/reference?error=Vorschau+abgelaufen.', status_code=303)
    result = import_reference_catalog(db, pending.raw)
    return RedirectResponse(f'/reference?imported={result.imported}&skipped={result.skipped}',
                            status_code=303)


@app.post('/reference/cancel')
def reference_cancel(token: str = Form(...)):
    preview_store.discard(token)
    return RedirectResponse('/reference', status_code=303)


@app.post('/reference/{reference_id}/delete')
def delete_reference(reference_id: int, db: Session = Depends(get_db)):
    reference = db.get(ReferenceEpisode, reference_id)
    if reference is None:
        return HTMLResponse('Referenzeintrag nicht gefunden', status_code=404)
    db.delete(reference)
    db.commit()
    return RedirectResponse('/reference?deleted=1', status_code=303)


@app.post('/reference/series-delete')
def delete_reference_series(series_name: str = Form(...), db: Session = Depends(get_db)):
    references = db.scalars(select(ReferenceEpisode).where(
        ReferenceEpisode.series_name == series_name)).all()
    if not references:
        return HTMLResponse('Referenzserie nicht gefunden', status_code=404)
    for reference in references:
        db.delete(reference)
    db.commit()
    return RedirectResponse(f'/reference?deleted={len(references)}', status_code=303)
