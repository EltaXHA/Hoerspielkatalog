from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .models import Episode, MediaItem, Series, Track


PAGE_SIZE = 100
VALID_SORTS = {"series", "title", "number"}
VALID_BOOLEAN_FILTERS = {"", "yes", "no"}
VALID_MEDIA = {"", "digital", "mc", "lp", "cd"}
VALID_STATUS = {"", "recognized", "corrected", "review"}


@dataclass(slots=True)
class SearchFilters:
    q: str = ""
    heard: str = ""
    favorite: str = ""
    wishlist: str = ""
    medium: str = ""
    status: str = ""
    sort: str = "series"
    page: int = 1

    def sanitized(self) -> "SearchFilters":
        return SearchFilters(
            q=self.q.strip()[:200],
            heard=self.heard if self.heard in VALID_BOOLEAN_FILTERS else "",
            favorite=self.favorite if self.favorite in VALID_BOOLEAN_FILTERS else "",
            wishlist=self.wishlist if self.wishlist in VALID_BOOLEAN_FILTERS else "",
            medium=self.medium if self.medium in VALID_MEDIA else "",
            status=self.status if self.status in VALID_STATUS else "",
            sort=self.sort if self.sort in VALID_SORTS else "series",
            page=max(1, self.page),
        )


@dataclass(slots=True)
class SearchResult:
    episodes: list[Episode]
    total: int
    page: int
    pages: int
    filters: SearchFilters


@dataclass(slots=True)
class ArchiveStatistics:
    series: int
    episodes: int
    tracks: int
    heard: int
    unheard: int
    favorites: int
    wishlist: int
    review: int
    media_counts: dict[str, int]
    largest_series: list[tuple[Series, int]]


def _apply_filters(query, filters: SearchFilters):
    if filters.q:
        term = f"%{filters.q}%"
        query = query.where(or_(
            Series.name.ilike(term), Episode.detected_title.ilike(term),
            Episode.manual_title.ilike(term), Episode.episode_number.ilike(term),
            Episode.manual_number.ilike(term),
        ))
    for name in ("heard", "favorite", "wishlist"):
        value = getattr(filters, name)
        if value:
            query = query.where(getattr(Episode, name).is_(value == "yes"))
    if filters.status:
        query = query.where(Episode.recognition_status == filters.status)
    if filters.medium == "digital":
        query = query.where(Episode.tracks.any())
    elif filters.medium:
        query = query.where(Episode.media_items.any(
            (MediaItem.medium == filters.medium) & MediaItem.owned.is_(True)))
    return query


def search_archive(db: Session, raw_filters: SearchFilters) -> SearchResult:
    filters = raw_filters.sanitized()
    base = _apply_filters(select(Episode).join(Series), filters)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    orders = {
        "series": (Series.name.collate("NOCASE"),
                   func.coalesce(Episode.manual_number, Episode.episode_number),
                   func.coalesce(Episode.manual_title, Episode.detected_title).collate("NOCASE")),
        "title": (func.coalesce(Episode.manual_title, Episode.detected_title).collate("NOCASE"),
                  Series.name.collate("NOCASE")),
        "number": (func.coalesce(Episode.manual_number, Episode.episode_number),
                   Series.name.collate("NOCASE"),
                   func.coalesce(Episode.manual_title, Episode.detected_title).collate("NOCASE")),
    }
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    filters.page = min(filters.page, pages)
    query = (base.options(selectinload(Episode.series), selectinload(Episode.tracks),
                          selectinload(Episode.media_items))
             .order_by(*orders[filters.sort])
             .offset((filters.page - 1) * PAGE_SIZE).limit(PAGE_SIZE))
    return SearchResult(list(db.scalars(query).all()), total, filters.page, pages, filters)


def archive_statistics(db: Session) -> ArchiveStatistics:
    episodes = db.scalar(select(func.count()).select_from(Episode)) or 0
    media_counts = {
        "digital": db.scalar(select(func.count(func.distinct(Track.episode_id)))) or 0,
    }
    for medium in ("mc", "lp", "cd"):
        media_counts[medium] = db.scalar(select(func.count(func.distinct(MediaItem.episode_id))).where(
            MediaItem.medium == medium, MediaItem.owned.is_(True))) or 0
    largest = db.execute(
        select(Series, func.count(Episode.id).label("episode_count"))
        .outerjoin(Episode).group_by(Series.id)
        .order_by(func.count(Episode.id).desc(), Series.name.collate("NOCASE")).limit(15)
    ).all()
    heard = db.scalar(select(func.count()).select_from(Episode).where(Episode.heard.is_(True))) or 0
    return ArchiveStatistics(
        series=db.scalar(select(func.count()).select_from(Series)) or 0,
        episodes=episodes,
        tracks=db.scalar(select(func.count()).select_from(Track)) or 0,
        heard=heard,
        unheard=episodes - heard,
        favorites=db.scalar(select(func.count()).select_from(Episode).where(
            Episode.favorite.is_(True))) or 0,
        wishlist=db.scalar(select(func.count()).select_from(Episode).where(
            Episode.wishlist.is_(True))) or 0,
        review=db.scalar(select(func.count()).select_from(Episode).where(
            Episode.recognition_status == "review")) or 0,
        media_counts=media_counts,
        largest_series=[(series, count) for series, count in largest],
    )
