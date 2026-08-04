from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .duplicate_repair import analyze_duplicate_tracks
from .models import Episode, Series, Track

VARIANT_SUFFIX = re.compile(
    r'\s+(?:cd|mc|lp|mp3|digital)(?:\s*[-_/]?\s*(?:rip|version|fassung))?\s*$', re.I,
)


@dataclass(slots=True)
class SeriesVariantProposal:
    target_id: int
    target_name: str
    source_id: int
    source_name: str
    target_episodes: int
    source_episodes: int
    target_tracks: int
    source_tracks: int
    outstanding_groups: int
    ambiguous_numbers: int

    @property
    def ready(self) -> bool:
        return self.outstanding_groups == 0 and self.ambiguous_numbers == 0


def canonical_series_name(name: str) -> str:
    value = name.strip()
    previous = None
    while previous != value:
        previous = value
        value = VARIANT_SUFFIX.sub('', value).strip(' -_')
    return value


def analyze_series_variants(db: Session) -> list[SeriesVariantProposal]:
    series = db.scalars(select(Series).order_by(Series.name.collate('NOCASE'))).all()
    groups: dict[str, list[Series]] = {}
    for item in series:
        groups.setdefault(canonical_series_name(item.name).casefold(), []).append(item)
    duplicate_analysis = analyze_duplicate_tracks(db, limit=10000)
    outstanding: dict[int, int] = {}
    for proposal in duplicate_analysis.proposals:
        outstanding[proposal.series_id] = outstanding.get(proposal.series_id, 0) + 1

    counts = {row.id: (row.episodes, row.tracks) for row in db.execute(
        select(Series.id, func.count(func.distinct(Episode.id)).label('episodes'),
               func.count(Track.id).label('tracks'))
        .outerjoin(Episode, Episode.series_id == Series.id)
        .outerjoin(Track, Track.episode_id == Episode.id)
        .group_by(Series.id)
    )}
    number_counts: dict[int, int] = {}
    duplicate_numbers = db.execute(
        select(Episode.series_id,
               func.ltrim(func.coalesce(Episode.manual_number, Episode.episode_number), '0'),
               func.count(Episode.id))
        .where(func.coalesce(Episode.manual_number, Episode.episode_number).is_not(None))
        .group_by(Episode.series_id,
                  func.ltrim(func.coalesce(Episode.manual_number, Episode.episode_number), '0'))
        .having(func.count(Episode.id) > 1)
    ).all()
    for series_id, _, _ in duplicate_numbers:
        number_counts[series_id] = number_counts.get(series_id, 0) + 1
    proposals: list[SeriesVariantProposal] = []
    for key, variants in groups.items():
        if len(variants) < 2:
            continue
        variants.sort(key=lambda item: (
            item.name.casefold() != key, len(item.name), item.name.casefold()))
        target = variants[0]
        for source in variants[1:]:
            target_counts = counts.get(target.id, (0, 0))
            source_counts = counts.get(source.id, (0, 0))
            proposals.append(SeriesVariantProposal(
                target.id, target.name, source.id, source.name,
                target_counts[0], source_counts[0], target_counts[1], source_counts[1],
                outstanding.get(target.id, 0) + outstanding.get(source.id, 0),
                number_counts.get(target.id, 0) + number_counts.get(source.id, 0),
            ))
    return proposals
