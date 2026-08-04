from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .duplicate_repair import MergeProposal, analyze_duplicate_tracks
from .models import Episode, Track


@dataclass(slots=True)
class EditionProposal:
    series_id: int
    series_name: str
    episode_ids: list[int]
    episode_number: str
    episode_title: str
    track_count: int
    similarity: int


@dataclass(slots=True)
class SeriesReanalysis:
    series_id: int
    series_name: str
    safe_proposals: list[MergeProposal]
    edition_proposals: list[EditionProposal]
    blocked_proposals: int

    @property
    def automatic_groups(self) -> int:
        return len(self.safe_proposals) + len(self.edition_proposals)

    @property
    def affected_entries(self) -> int:
        return sum(len(item.episode_ids) for item in [*self.safe_proposals,
                                                       *self.edition_proposals])

    @property
    def track_count(self) -> int:
        return sum(item.track_count for item in [*self.safe_proposals,
                                                  *self.edition_proposals])


def normalize_edition_title(title: str) -> str:
    value = re.sub(r'\b(?:mc|cd|lp|digital)(?:\s*[-_/]?\s*(?:version|fassung|rip))?\b',
                   ' ', title.casefold())
    value = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode('ascii')
    value = value.replace('ae', 'a').replace('oe', 'o').replace('ue', 'u').replace('ss', 's')
    return ''.join(character for character in value if character.isalnum())


def _edition_similarity(titles: list[str]) -> int:
    normalized = [normalize_edition_title(title) for title in titles]
    if any(not title for title in normalized):
        return 0
    scores = [SequenceMatcher(None, left, right).ratio()
              for index, left in enumerate(normalized)
              for right in normalized[index + 1:]]
    return round(min(scores, default=0) * 100)


def analyze_existing_collection(db: Session) -> list[SeriesReanalysis]:
    """Fasst sichere Neuordnungen zusammen und sperrt überlappende Gruppen."""
    analysis = analyze_duplicate_tracks(db, limit=100_000)
    per_series: dict[int, list[MergeProposal]] = {}
    for proposal in analysis.proposals:
        per_series.setdefault(proposal.series_id, []).append(proposal)

    structural: dict[int, tuple[list[MergeProposal], int]] = {}
    structurally_involved: set[int] = set()
    for series_id, proposals in per_series.items():
        structurally_involved.update(
            episode_id for proposal in proposals for episode_id in proposal.episode_ids)
        occurrences = Counter(
            episode_id for proposal in proposals for episode_id in proposal.episode_ids)
        safe = [proposal for proposal in proposals
                if all(occurrences[episode_id] == 1 for episode_id in proposal.episode_ids)]
        structural[series_id] = (safe, len(proposals) - len(safe))

    episodes = db.scalars(select(Episode).options(selectinload(Episode.series))).all()
    track_counts = dict(db.execute(
        select(Track.episode_id, func.count(Track.id)).group_by(Track.episode_id)
    ).all())
    numbered: dict[tuple[int, str], list[Episode]] = {}
    for episode in episodes:
        if episode.id in structurally_involved or not episode.display_number:
            continue
        number_key = episode.display_number.lstrip('0') or '0'
        numbered.setdefault((episode.series_id, number_key), []).append(episode)
    editions: dict[int, list[EditionProposal]] = {}
    for (series_id, _), group in numbered.items():
        if len(group) < 2:
            continue
        similarity = _edition_similarity([episode.display_title for episode in group])
        if similarity < 82:
            continue
        representative = max(group, key=lambda episode: (track_counts.get(episode.id, 0),
                                                           -episode.id))
        editions.setdefault(series_id, []).append(EditionProposal(
            series_id=series_id,
            series_name=representative.series.name,
            episode_ids=sorted(episode.id for episode in group),
            episode_number=representative.display_number,
            episode_title=representative.display_title,
            track_count=sum(track_counts.get(episode.id, 0) for episode in group),
            similarity=similarity,
        ))

    summaries: list[SeriesReanalysis] = []
    series_ids = set(structural) | set(editions)
    for series_id in series_ids:
        safe, blocked = structural.get(series_id, ([], 0))
        edition_proposals = editions.get(series_id, [])
        if not safe and not edition_proposals:
            continue
        series_name = (safe[0].series_name if safe else edition_proposals[0].series_name)
        summaries.append(SeriesReanalysis(
            series_id=series_id,
            series_name=series_name,
            safe_proposals=safe,
            edition_proposals=edition_proposals,
            blocked_proposals=blocked,
        ))
    summaries.sort(key=lambda item: (-item.affected_entries, item.series_name.casefold()))
    return summaries
