from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Episode, ReferenceEpisode, Series
from .parser import decode_directory_list

HEADER_ALIASES = {
    "series_name": {"serie", "series", "series_name", "serienname"},
    "episode_number": {"folge", "nummer", "number", "episode_number", "folgennummer"},
    "official_title": {"titel", "title", "official_title", "folgentitel"},
    "publisher": {"label", "verlag", "publisher"},
    "release_year": {"jahr", "year", "release_year", "erscheinungsjahr"},
}


@dataclass(slots=True)
class ReferenceRow:
    series_name: str
    episode_number: str | None
    official_title: str
    publisher: str | None
    release_year: int | None
    valid: bool = True
    error: str | None = None


@dataclass(slots=True)
class ReferencePreview:
    encoding: str
    total_count: int
    valid_count: int
    invalid_count: int
    existing_count: int
    new_count: int
    rows: list[ReferenceRow]


@dataclass(slots=True)
class ReferenceImportResult:
    imported: int
    skipped: int


@dataclass(slots=True)
class CatalogComparison:
    reference_count: int
    matched_count: int
    missing: list[ReferenceEpisode]
    duplicates: list[tuple[str, str, list[Episode]]]


def _canonical_headers(fieldnames: list[str] | None) -> dict[str, str]:
    available = {name.strip().casefold(): name for name in (fieldnames or [])}
    result: dict[str, str] = {}
    for target, aliases in HEADER_ALIASES.items():
        source = next((available[name] for name in aliases if name in available), None)
        if source:
            result[target] = source
    if "series_name" not in result or "official_title" not in result:
        raise ValueError("Die CSV-Datei benötigt mindestens die Spalten Serie und Titel.")
    return result


def parse_reference_csv(raw: bytes) -> tuple[list[ReferenceRow], str]:
    text, encoding = decode_directory_list(raw)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel_semicolon
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    headers = _canonical_headers(reader.fieldnames)
    rows: list[ReferenceRow] = []
    for source in reader:
        series_name = (source.get(headers["series_name"]) or "").strip()
        title = (source.get(headers["official_title"]) or "").strip()
        number = (source.get(headers.get("episode_number", "")) or "").strip() or None
        publisher = (source.get(headers.get("publisher", "")) or "").strip() or None
        year_text = (source.get(headers.get("release_year", "")) or "").strip()
        year = int(year_text) if year_text.isdigit() and len(year_text) == 4 else None
        valid = bool(series_name and title)
        rows.append(ReferenceRow(series_name, number, title, publisher, year, valid,
                                 None if valid else "Serie oder Titel fehlt"))
    return rows, encoding


def _key(series_name: str, number: str | None, title: str) -> tuple[str, str, str]:
    return series_name.casefold(), (number or "").lstrip("0"), title.casefold()


def preview_reference_catalog(db: Session, raw: bytes, limit: int = 200) -> ReferencePreview:
    rows, encoding = parse_reference_csv(raw)
    existing = {_key(item.series_name, item.episode_number, item.official_title)
                for item in db.scalars(select(ReferenceEpisode)).all()}
    valid_rows = [row for row in rows if row.valid]
    existing_count = sum(_key(row.series_name, row.episode_number, row.official_title) in existing
                         for row in valid_rows)
    return ReferencePreview(encoding, len(rows), len(valid_rows), len(rows) - len(valid_rows),
                            existing_count, len(valid_rows) - existing_count, rows[:limit])


def import_reference_catalog(db: Session, raw: bytes) -> ReferenceImportResult:
    rows, _ = parse_reference_csv(raw)
    existing = {_key(item.series_name, item.episode_number, item.official_title)
                for item in db.scalars(select(ReferenceEpisode)).all()}
    imported = skipped = 0
    for row in rows:
        key = _key(row.series_name, row.episode_number, row.official_title)
        if not row.valid or key in existing:
            skipped += 1
            continue
        db.add(ReferenceEpisode(series_name=row.series_name, episode_number=row.episode_number,
                                official_title=row.official_title, publisher=row.publisher,
                                release_year=row.release_year))
        existing.add(key)
        imported += 1
    db.commit()
    return ReferenceImportResult(imported, skipped)


def compare_catalog(db: Session) -> CatalogComparison:
    references = db.scalars(select(ReferenceEpisode).order_by(
        ReferenceEpisode.series_name, ReferenceEpisode.episode_number,
        ReferenceEpisode.official_title)).all()
    series = db.scalars(select(Series)).all()
    private_by_series = {item.name.casefold(): item for item in series}
    missing: list[ReferenceEpisode] = []
    matched = 0
    for reference in references:
        private_series = private_by_series.get(reference.series_name.casefold())
        candidates = private_series.episodes if private_series else []
        ref_number = (reference.episode_number or "").lstrip("0")
        found = any(
            (ref_number and (episode.display_number or "").lstrip("0") == ref_number)
            or (not ref_number and episode.display_title.casefold() == reference.official_title.casefold())
            for episode in candidates
        )
        if found:
            matched += 1
        else:
            missing.append(reference)

    duplicates: list[tuple[str, str, list[Episode]]] = []
    for private_series in series:
        groups: dict[str, list[Episode]] = {}
        for episode in private_series.episodes:
            key = (episode.display_number or episode.display_title).lstrip("0").casefold()
            groups.setdefault(key, []).append(episode)
        duplicates.extend((private_series.name, key, episodes)
                          for key, episodes in groups.items() if len(episodes) > 1)
    return CatalogComparison(len(references), matched, missing, duplicates)
