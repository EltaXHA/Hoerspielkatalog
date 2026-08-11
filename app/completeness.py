from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from .folder_browser import FolderSeries
from .models import ReferenceEpisode


@dataclass(slots=True)
class SeriesCompleteness:
    state: str
    detected_count: int
    detected_max: int | None
    reference_count: int = 0
    matched_count: int = 0
    missing_numbers: tuple[str, ...] = ()

    @property
    def short_missing(self) -> str:
        shown = self.missing_numbers[:8]
        text = ", ".join(shown)
        remaining = len(self.missing_numbers) - len(shown)
        return f"{text} (+{remaining})" if remaining else text


def completeness_by_series(
        db: Session, rows: list[FolderSeries]) -> dict[str, SeriesCompleteness]:
    reference_groups: dict[str, list[ReferenceEpisode]] = {}
    for reference in db.scalars(select(ReferenceEpisode)):
        reference_groups.setdefault(_series_key(reference.series_name), []).append(reference)

    result: dict[str, SeriesCompleteness] = {}
    for row in rows:
        numbers = row.episode_numbers
        references = reference_groups.get(_series_key(row.name), [])
        numbered_references = {
            _number_key(reference.episode_number)
            for reference in references
            if _number_key(reference.episode_number) is not None
        }
        if references and len(numbered_references) == len(references):
            present = {str(number) for number in numbers}
            missing = tuple(sorted(
                numbered_references - present,
                key=lambda value: (int(value), value),
            ))
            result[row.name] = SeriesCompleteness(
                state="complete" if not missing else "missing",
                detected_count=len(numbers),
                detected_max=max(numbers) if numbers else None,
                reference_count=len(references),
                matched_count=len(numbered_references) - len(missing),
                missing_numbers=missing,
            )
        else:
            result[row.name] = SeriesCompleteness(
                state="unverified" if numbers else "unnumbered",
                detected_count=len(numbers),
                detected_max=max(numbers) if numbers else None,
            )
    return result


def _series_key(value: str) -> str:
    value = re.sub(r"\([^)]*\)", " ", value)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _number_key(value: str | None) -> str | None:
    if not value or not value.strip().isdigit():
        return None
    return str(int(value.strip()))
