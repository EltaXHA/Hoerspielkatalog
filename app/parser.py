from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PureWindowsPath

AUDIO_EXTENSIONS = {'.mp3', '.m4a', '.ogg', '.flac', '.wav'}
COVER_NAMES_ORDERED = ('cover.jpg', 'folder.jpg', 'front.jpg', 'albumartsmall.jpg')
COVER_NAMES = set(COVER_NAMES_ORDERED)
COVER_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
COVER_EXCLUDES = re.compile(r'\b(?:back|backside|rear|rückseite|rueckseite)\b', re.I)
PUBLISHERS = [
    'EUROPA', 'Karussell', 'Maritim', 'Kiosk', 'Poly', 'Polyband', 'Teldec',
    'Tonstudio Braun', 'Zauberstern', 'Edel', 'Ravensburger', 'Goya LiT',
]
TRACK_ONLY = re.compile(r'^(?:track|titel|audio|cd\s*\d+\s*track)\s*[#._ -]*(\d{1,3})$', re.I)
TRACK_IN_NAME = re.compile(r'\btrack\s*[#._ -]*(\d{1,3})\b', re.I)
LEADING_TRACK = re.compile(r'^(\d{1,3})\s*[. _-]+\s*(.+)$', re.I)
MIDDLE_TRACK = re.compile(r'^.+?\s+-\s+(\d{1,3})\s+-\s+(.+)$', re.I)
PAREN_TRACK = re.compile(r'^\((\d{1,3})\)\s*(?:\[[^]]+\]\s*)?(.+)$', re.I)
TRAILING_TRACK = re.compile(r'^(.+?)\s+[-_.]\s*(\d{1,3})$', re.I)
NUMBERED_CHAPTER_TRACK = re.compile(
    r'^(\d{1,3})\s*[. _-]+\s*(.+?(?:[\s_-])(?:kapitel|teil)\s*\d{1,3}.*)$', re.I,
)
EXPLICIT_EPISODE_PART = re.compile(
    r'^\d{1,4}\s*[-_. ]+\s*(?:(?:folge|fall)|.+?[,;]\s*(?:folge|fall))'
    r'\s*(\d{1,4})\s*[-_:., ]+\s*(.+?)'
    r'(?:\s*[,(_ -]+\s*teil\s*(\d{1,3})\)?)?$', re.I,
)
SPECIAL_CONTAINER = re.compile(r'\b(?:special|sonder)(?:\s*[-_/]?\s*folgen?)?\b', re.I)

# Folge + Teil erkennen, z. B. 01a, 01 b, Folge 01 Teil 2, 001 Seite A, 01 CD1.
PART_PATTERNS = [
    re.compile(r'^(?P<number>\d{1,4})\s*(?P<part>[ab])(?:\s*[-_.:]?\s*)(?P<title>.*)$', re.I),
    re.compile(r'^(?:folge\s*)?(?P<number>\d{1,4})\s*[-_.:]?\s*(?:seite\s*)(?P<part>[ab])\s*[-_.:]?\s*(?P<title>.*)$', re.I),
    re.compile(r'^(?:folge\s*)?(?P<number>\d{1,4})\s*[-_.:]?\s*(?:teil\s*)(?P<part>\d{1,2})\s*[-_.:]?\s*(?P<title>.*)$', re.I),
    re.compile(r'^(?:folge\s*)?(?P<number>\d{1,4})\s*[-_.:]?\s*(?:cd|disc|disk)\s*(?P<part>\d{1,2})\s*[-_.:]?\s*(?P<title>.*)$', re.I),
    re.compile(r'^(?P<number>\d{1,4})\s*[-_.]\s*(?P<part>\d{1,2})\s*[-_.:]\s*(?P<title>.+)$', re.I),
]


@dataclass(slots=True)
class ParsedAudio:
    original_path: str
    series_name: str
    filename: str
    extension: str
    episode_key: str
    episode_number: str | None
    episode_title: str
    track_number: int | None
    track_title: str | None
    part_label: str | None
    publisher: str | None
    year_text: str | None
    recognition_status: str
    confidence: int
    episode_cover_path: str | None = None


def decode_directory_list(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw.decode('utf-8-sig'), 'utf-8-sig'
    try:
        return raw.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return raw.decode('cp850', errors='replace'), 'cp850'


def cover_name_rank(filename: str) -> int | None:
    """Bewertet Frontcover bevorzugt und schließt erkennbare Rückseiten aus."""
    path = PureWindowsPath(filename)
    name = path.name.casefold()
    if path.suffix.casefold() not in COVER_EXTENSIONS or COVER_EXCLUDES.search(path.stem):
        return None
    if name in COVER_NAMES:
        return COVER_NAMES_ORDERED.index(name)
    stem = path.stem.casefold()
    if 'front' in stem:
        return 10
    if 'cover' in stem:
        return 20
    if 'folder' in stem:
        return 30
    return 50


def _metadata_from_series_folder(folder: str) -> tuple[str, str | None, str | None]:
    publisher = next((p for p in PUBLISHERS if p.casefold() in folder.casefold()), None)
    years = re.findall(r'\b(?:19|20)\d{2}\b', folder)
    year_text = '–'.join(dict.fromkeys(years)) if years else None
    cleaned = re.sub(r'\s*\([^)]*\)\s*', ' ', folder)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' -')
    return cleaned or folder.strip(), publisher, year_text


def _episode_and_title(stem: str) -> tuple[str | None, str, int]:
    patterns = [
        re.compile(r'^.+?\s*[-_.:]\s*E(\d{1,4})\s*[-_.:]\s*(.+)$', re.I),
        re.compile(r'^.+?\s+(\d{1,4})\s*CD\s*[-_.:]\s*(.+)$', re.I),
        re.compile(r'^.*?\s+(\d{1,4})\s*[-_.:]\s*(.+)$', re.I),
        re.compile(r'^(?:folge\s*)?(\d{1,4})\s*[-_.:]\s*(.+)$', re.I),
        re.compile(r'^(.+?)\s*[-_.:]\s*(?:folge\s*)?(\d{1,4})\s*[-_.:]\s*(.+)$', re.I),
        re.compile(r'^.+?\s*[-_.:]\s*(\d{1,4})\s+(.+)$', re.I),
        re.compile(r'^(\d{1,4})\s+(.+)$', re.I),
        re.compile(r'^.+?\s+(\d{1,4})\s+(.+)$', re.I),
    ]
    for index, pattern in enumerate(patterns):
        match = pattern.match(stem.strip())
        if not match:
            continue
        if index == 4:
            number, title = match.group(2), match.group(3)
        else:
            number, title = match.group(1), match.group(2)
        return number.zfill(3), title.strip(' -_.'), 85 if index < 6 else 70
    return None, stem.strip() or 'Unbekannte Folge', 25


def _part_info(stem: str) -> tuple[str, str, str, int] | None:
    value = stem.strip()
    for pattern in PART_PATTERNS:
        match = pattern.match(value)
        if not match:
            continue
        number = match.group('number').zfill(3)
        raw_part = match.group('part')
        title = (match.groupdict().get('title') or '').strip(' -_.')
        if raw_part.casefold() in {'a', 'b'}:
            part_label = f'Seite {raw_part.upper()}'
            part_order = 1 if raw_part.casefold() == 'a' else 2
        else:
            part_label = f'Teil {int(raw_part)}'
            part_order = int(raw_part)
        return number, part_label, title or part_label, part_order
    return None


def _parent_episode(path: PureWindowsPath) -> tuple[str | None, str, int]:
    parent = path.parent.name
    number, title, confidence = _episode_and_title(parent)
    if number or parent:
        return number, title, max(confidence, 65)
    return None, path.stem, 20


def _episode_folder(path: PureWindowsPath, root_index: int) -> tuple[PureWindowsPath, str | None, str] | None:
    """Findet den nächsten nummerierten Folgenordner oberhalb optionaler CD-Unterordner."""
    folders = list(path.parents)
    series_root = PureWindowsPath(*path.parts[:root_index + 1])
    candidates: list[PureWindowsPath] = []
    for folder in folders:
        if str(folder).casefold() == str(series_root).casefold():
            break
        candidates.append(folder)
        number, title, confidence = _episode_and_title(folder.name)
        if number and confidence >= 70:
            return folder, number, title
    for folder in candidates:
        if SPECIAL_CONTAINER.search(folder.parent.name):
            title = re.sub(r'^TKKG\s*[-_:]\s*', '', folder.name, flags=re.I).strip()
            return folder, None, title or folder.name
    return None


def _generic_track_info(stem: str) -> tuple[int | None, str | None]:
    embedded = TRACK_IN_NAME.search(stem)
    if embedded:
        number = int(embedded.group(1))
        title = stem[embedded.end():].strip(' -_.') or None
        return number, title
    middle = MIDDLE_TRACK.match(stem)
    if middle:
        return int(middle.group(1)), middle.group(2).strip(' -_.') or None
    parenthesized = PAREN_TRACK.match(stem)
    if parenthesized:
        return int(parenthesized.group(1)), parenthesized.group(2).strip(' -_.') or None
    leading = LEADING_TRACK.match(stem)
    if leading:
        return int(leading.group(1)), leading.group(2).strip(' -_.') or None
    return None, None


def parse_audio_path(path_text: str) -> ParsedAudio | None:
    path_text = path_text.strip().strip('"')
    if not path_text:
        return None
    path = PureWindowsPath(path_text)
    extension = path.suffix.lower()
    if extension not in AUDIO_EXTENSIONS:
        return None

    parts = path.parts
    root_index = 1 if path.drive else 0
    if len(parts) <= root_index + 1:
        return None

    series_folder = parts[root_index]
    series_name, publisher, year_text = _metadata_from_series_folder(series_folder)
    track_match = TRACK_ONLY.match(path.stem.strip())
    deep_enough = len(parts) > root_index + 2
    part = _part_info(path.stem)
    explicit_part = EXPLICIT_EPISODE_PART.match(path.stem.strip())
    episode_folder = _episode_folder(path, root_index)
    generic_track_number, generic_track_title = _generic_track_info(path.stem)
    trailing_track = TRAILING_TRACK.match(path.stem.strip())
    numbered_chapter_track = NUMBERED_CHAPTER_TRACK.match(path.stem.strip())

    if explicit_part:
        number = explicit_part.group(1).zfill(3)
        title = explicit_part.group(2).strip(' -_.,')
        part_number = int(explicit_part.group(3)) if explicit_part.group(3) else None
        source_key = f'number:{str(path.parent).casefold()}:{number}'
        track_number = part_number
        track_title = title
        part_label = f'Teil {part_number}' if part_number else None
        confidence = 96
    elif episode_folder and (generic_track_number is not None or track_match):
        folder, number, title = episode_folder
        middle_match = MIDDLE_TRACK.match(path.stem)
        repeated_episode_number = bool(
            number is not None and generic_track_number is not None
            and generic_track_number == int(number) and middle_match
            and TRACK_IN_NAME.search(path.stem) is None
        )
        source_key = f'folder:{str(folder).casefold()}'
        track_number = (None if repeated_episode_number else generic_track_number
                        if generic_track_number is not None
                        else int(track_match.group(1)))
        track_title = generic_track_title
        part_label = None
        confidence = 92
    elif episode_folder:
        folder, number, title = episode_folder
        source_key = f'folder:{str(folder).casefold()}'
        track_number = None
        track_title = None
        part_label = None
        confidence = 90
    elif track_match and deep_enough:
        number, title, confidence = _parent_episode(path)
        source_key = f'folder:{str(path.parent).casefold()}'
        track_number = int(track_match.group(1))
        track_title = None
        part_label = None
    elif numbered_chapter_track and deep_enough:
        number = None
        title = path.parent.name.strip() or path.stem
        source_key = f'folder:{str(path.parent).casefold()}'
        track_number = int(numbered_chapter_track.group(1))
        track_title = numbered_chapter_track.group(2).strip(' -_.') or None
        part_label = None
        confidence = 88
    elif trailing_track and deep_enough:
        # Ein eigener, unnummerierter Albumordner mit fortlaufend nummerierten
        # Dateien beschreibt ein Hörspiel mit mehreren Tracks, keine Einzelfolgen.
        number = None
        title = path.parent.name.strip() or path.stem
        source_key = f'folder:{str(path.parent).casefold()}'
        track_number = int(trailing_track.group(2))
        track_title = trailing_track.group(1).strip(' -_.') or None
        part_label = None
        confidence = 82
    elif part:
        number, part_label, track_title, track_number = part
        # Alle Seiten/Teile derselben Nummer im gleichen Ordner werden zu einer Veröffentlichung.
        source_key = f'number:{str(path.parent).casefold()}:{number}'
        title = f'Folge {int(number)}'
        confidence = 96
    else:
        number, title, confidence = _episode_and_title(path.stem)
        source_key = f'file:{path_text.casefold()}'
        track_number = None
        track_title = title
        part_label = None

    status = 'recognized' if confidence >= 70 else 'review'
    return ParsedAudio(
        original_path=path_text,
        series_name=series_name,
        filename=path.name,
        extension=extension.lstrip('.'),
        episode_key=source_key,
        episode_number=number,
        episode_title=title,
        track_number=track_number,
        track_title=track_title,
        part_label=part_label,
        publisher=publisher,
        year_text=year_text,
        recognition_status=status,
        confidence=confidence,
    )


def find_covers(lines: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    series_covers: dict[str, str] = {}
    folder_covers: dict[str, str] = {}
    ranked: dict[str, int] = {}
    folder_ranked: dict[str, int] = {}
    for raw in lines:
        line = raw.strip().strip('"')
        if not line:
            continue
        path = PureWindowsPath(line)
        rank = cover_name_rank(path.name)
        if rank is None:
            continue
        folder_key = str(path.parent).casefold()
        if folder_key not in folder_ranked or rank < folder_ranked[folder_key]:
            folder_covers[folder_key] = line
            folder_ranked[folder_key] = rank
        parts = path.parts
        root_index = 1 if path.drive else 0
        if len(parts) <= root_index + 1:
            continue
        series_name, _, _ = _metadata_from_series_folder(parts[root_index])
        if series_name not in ranked or rank < ranked[series_name]:
            series_covers[series_name] = line
            ranked[series_name] = rank
    return series_covers, folder_covers
