from __future__ import annotations

from pathlib import Path, PureWindowsPath
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.orm import Session, selectinload

from .database import Base, SessionLocal, engine
from .importers import import_directory_listing, refresh_cover_paths
from .models import Episode, ImportRun, MediaItem, Series, Track

BASE_DIR = Path(__file__).resolve().parent
COLLECTION_ROOT = PureWindowsPath('Z:\\')
MEDIA_TYPES = (('digital', 'Digital / MP3'), ('mc', 'MC'), ('lp', 'LP'), ('cd', 'CD'))

app = FastAPI(title='Hörspielarchiv', version='0.5.0')
app.mount('/static', StaticFiles(directory=BASE_DIR / 'static'), name='static')
templates = Jinja2Templates(directory=BASE_DIR / 'templates')


@app.on_event('startup')
def startup() -> None:
    Base.metadata.create_all(bind=engine)
    episode_columns = {column['name'] for column in inspect(engine).get_columns('episodes')}
    track_columns = {column['name'] for column in inspect(engine).get_columns('tracks')}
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


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _safe_local_cover(path_text: str | None) -> Path | None:
    if not path_text:
        return None
    candidate_windows = PureWindowsPath(path_text)
    if candidate_windows.drive.casefold() != COLLECTION_ROOT.drive.casefold():
        return None
    if candidate_windows.suffix.casefold() not in {'.jpg', '.jpeg', '.png', '.webp'}:
        return None
    candidate = Path(path_text)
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
                storage_location=(str(COLLECTION_ROOT) if medium == 'digital' and episode.tracks else None),
            )
            db.add(item)
            existing[medium] = item
    db.flush()
    return existing


@app.get('/', response_class=HTMLResponse)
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
    return templates.TemplateResponse(request, 'dashboard.html', {'stats': stats, 'rows': rows, 'q': q, 'collection_root': str(COLLECTION_ROOT)})


@app.get('/series/{series_id}', response_class=HTMLResponse)
def series_detail(series_id: int, request: Request, db: Session = Depends(get_db)):
    series = db.scalar(select(Series).where(Series.id == series_id).options(selectinload(Series.episodes).selectinload(Episode.tracks)))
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
    valid = {key for key, _ in MEDIA_TYPES}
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
def review_page(request: Request, db: Session = Depends(get_db)):
    episodes = db.scalars(select(Episode).where(Episode.recognition_status == 'review').options(selectinload(Episode.series), selectinload(Episode.tracks)).order_by(Episode.series_id, Episode.detected_title)).all()
    return templates.TemplateResponse(request, 'review.html', {'episodes': episodes})


@app.get('/series/{series_id}/cover')
def series_cover(series_id: int, db: Session = Depends(get_db)):
    series = db.get(Series, series_id)
    cover = _safe_local_cover(series.cover_path if series else None)
    return FileResponse(cover) if cover else RedirectResponse('/static/cover-placeholder.svg', status_code=307)


@app.get('/episodes/{episode_id}/cover')
def episode_cover(episode_id: int, db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    cover = _safe_local_cover(episode.cover_path if episode else None)
    if not cover and episode:
        cover = _safe_local_cover(episode.series.cover_path)
    return FileResponse(cover) if cover else RedirectResponse('/static/cover-placeholder.svg', status_code=307)


@app.post('/episodes/{episode_id}/edit')
def edit_episode(episode_id: int, number: str = Form(''), title: str = Form(''), db: Session = Depends(get_db)):
    episode = db.get(Episode, episode_id)
    if not episode:
        return HTMLResponse('Folge nicht gefunden', status_code=404)
    episode.manual_number = number.strip() or None
    episode.manual_title = title.strip() or None
    episode.recognition_status = 'corrected' if (episode.manual_number or episode.manual_title) else ('recognized' if episode.confidence >= 70 else 'review')
    series_id = episode.series_id
    db.commit()
    return RedirectResponse(f'/series/{series_id}#episode-{episode_id}', status_code=303)


@app.post('/series/{series_id}/merge')
def merge_episodes(series_id: int, episode_ids: list[int] = Form(...), number: str = Form(''), title: str = Form(''), db: Session = Depends(get_db)):
    episodes = db.scalars(select(Episode).where(Episode.series_id == series_id, Episode.id.in_(episode_ids)).options(selectinload(Episode.tracks))).all()
    if len(episodes) < 2:
        return RedirectResponse(f'/series/{series_id}?merge_error=1', status_code=303)
    episodes.sort(key=lambda item: item.id)
    target = episodes[0]
    target.source_key = f'manual:{uuid4()}'
    target.manual_number = number.strip() or target.display_number
    target.manual_title = title.strip() or target.display_title
    target.recognition_status = 'corrected'
    target.confidence = 100
    for source in episodes[1:]:
        for track in list(source.tracks):
            track.episode_id = target.id
        db.delete(source)
    db.commit()
    return RedirectResponse(f'/series/{series_id}#episode-{target.id}', status_code=303)


@app.get('/import', response_class=HTMLResponse)
def import_form(request: Request, db: Session = Depends(get_db)):
    runs = db.scalars(select(ImportRun).order_by(ImportRun.created_at.desc()).limit(10)).all()
    return templates.TemplateResponse(request, 'import.html', {'collection_root': str(COLLECTION_ROOT), 'runs': runs})


@app.post('/import')
async def import_file(upload: UploadFile = File(...), db: Session = Depends(get_db)):
    result = import_directory_listing(db, await upload.read(), upload.filename)
    return RedirectResponse(f'/?imported={result.imported}&skipped={result.skipped}&episodes={result.episode_count}&covers={result.cover_count}&encoding={result.encoding}', status_code=303)


@app.post('/covers/refresh')
def refresh_covers(db: Session = Depends(get_db)):
    result = refresh_cover_paths(db, str(COLLECTION_ROOT))
    return RedirectResponse(f'/?covers_refreshed={result}', status_code=303)
