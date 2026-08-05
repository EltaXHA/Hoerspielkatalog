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
from .parser import parse_audio_path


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
class MetadataProposal:
    episode_id: int
    episode_number: str | None
    episode_title: str
    confidence: int


@dataclass(slots=True)
class SeriesReanalysis:
    series_id: int
    series_name: str
    safe_proposals: list[MergeProposal]
    edition_proposals: list[EditionProposal]
    metadata_proposals: list[MetadataProposal]
    blocked_proposals: int

    @property
    def automatic_groups(self) -> int:
        return len(self.safe_proposals) + len(self.edition_proposals)

    @property
    def metadata_updates(self) -> int:
        return len(self.metadata_proposals)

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

    edition_involved = {
        episode_id for proposals in editions.values()
        for proposal in proposals for episode_id in proposal.episode_ids
    }
    paths_by_episode: dict[int, list[str]] = {}
    for episode_id, original_path in db.execute(select(Track.episode_id, Track.original_path)):
        paths_by_episode.setdefault(episode_id, []).append(original_path)
    metadata: dict[int, list[MetadataProposal]] = {}
    for episode in episodes:
        if (episode.id in structurally_involved or episode.id in edition_involved
                or episode.manual_number or episode.manual_title
                or episode.recognition_status == 'corrected'):
            continue
        parsed_items = [parse_audio_path(path) for path in paths_by_episode.get(episode.id, [])]
        if not parsed_items or any(item is None for item in parsed_items):
            continue
        keys = {item.episode_key for item in parsed_items}
        identities = {(item.episode_number, item.episode_title) for item in parsed_items}
        confidence = min(item.confidence for item in parsed_items)
        if len(keys) != 1 or len(identities) != 1 or confidence < 70:
            continue
        number, title = next(iter(identities))
        if (episode.episode_number, episode.detected_title,
                episode.recognition_status, episode.confidence) == (
                number, title, 'recognized', confidence):
            continue
        metadata.setdefault(episode.series_id, []).append(MetadataProposal(
            episode_id=episode.id,
            episode_number=number,
            episode_title=title,
            confidence=confidence,
        ))

    summaries: list[SeriesReanalysis] = []
    series_ids = set(structural) | set(editions) | set(metadata)
    for series_id in series_ids:
        safe, blocked = structural.get(series_id, ([], 0))
        edition_proposals = editions.get(series_id, [])
        metadata_proposals = metadata.get(series_id, [])
        if not safe and not edition_proposals and not metadata_proposals:
            continue
        series_name = (safe[0].series_name if safe else
                       edition_proposals[0].series_name if edition_proposals else
                       next(episode.series.name for episode in episodes
                            if episode.series_id == series_id))
        summaries.append(SeriesReanalysis(
            series_id=series_id,
            series_name=series_name,
            safe_proposals=safe,
            edition_proposals=edition_proposals,
            metadata_proposals=metadata_proposals,
            blocked_proposals=blocked,
        ))
    summaries.sort(key=lambda item: (-item.affected_entries, item.series_name.casefold()))
    return summaries
