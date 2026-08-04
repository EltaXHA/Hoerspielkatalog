from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Episode, Series, Track
from .parser import parse_audio_path


@dataclass(slots=True)
class MergeProposal:
    series_id: int
    series_name: str
    episode_ids: list[int]
    episode_number: str | None
    episode_title: str
    track_count: int
    reason: str


@dataclass(slots=True)
class DuplicateAnalysis:
    total_proposals: int
    affected_entries: int
    proposals: list[MergeProposal]


def analyze_duplicate_tracks(db: Session, limit: int = 200,
                             series_query: str = '') -> DuplicateAnalysis:
    """Findet nur Gruppen, die der neue Parser auf denselben Quellschlüssel abbildet."""
    query = (select(Track, Episode, Series)
        .join(Episode, Track.episode_id == Episode.id)
        .join(Series, Episode.series_id == Series.id))
    if series_query.strip():
        query = query.where(Series.name.ilike(f'%{series_query.strip()}%'))
    rows = db.execute(query).all()
    groups: dict[tuple[int, str], dict] = {}
    for track, episode, series in rows:
        parsed = parse_audio_path(track.original_path)
        if parsed is None:
            continue
        key = (series.id, parsed.episode_key)
        group = groups.setdefault(key, {
            'series': series, 'episode_ids': set(), 'parsed': parsed, 'track_count': 0,
        })
        group['episode_ids'].add(episode.id)
        group['track_count'] += 1

    proposals: list[MergeProposal] = []
    for group in groups.values():
        episode_ids = sorted(group['episode_ids'])
        if len(episode_ids) < 2:
            continue
        parsed = group['parsed']
        proposals.append(MergeProposal(
            series_id=group['series'].id,
            series_name=group['series'].name,
            episode_ids=episode_ids,
            episode_number=parsed.episode_number,
            episode_title=parsed.episode_title,
            track_count=group['track_count'],
            reason='Mehrere Tracks gehören laut Ordner- und Dateistruktur eindeutig zu einer Folge.',
        ))
    proposals.sort(key=lambda item: (-len(item.episode_ids), item.series_name.casefold(),
                                     item.episode_number or ''))
    return DuplicateAnalysis(len(proposals), sum(len(item.episode_ids) for item in proposals),
                             proposals[:limit])
