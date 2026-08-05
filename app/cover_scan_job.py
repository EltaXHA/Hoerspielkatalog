from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock, Thread

from .database import SessionLocal
from .embedded_covers import refresh_embedded_covers


@dataclass(slots=True)
class CoverScanProgress:
    state: str = 'idle'
    total: int = 0
    processed: int = 0
    covers_found: int = 0
    current_series: str = ''
    error: str = ''


class CoverScanJob:
    def __init__(self) -> None:
        self._lock = Lock()
        self._progress = CoverScanProgress()

    def status(self) -> dict[str, str | int]:
        with self._lock:
            return asdict(self._progress)

    def start(self, series_names: list[str], cache_dir: Path) -> bool:
        with self._lock:
            if self._progress.state == 'running':
                return False
            self._progress = CoverScanProgress(state='running', total=len(series_names))
        Thread(target=self._run, args=(series_names, cache_dir), daemon=True).start()
        return True

    def _run(self, series_names: list[str], cache_dir: Path) -> None:
        try:
            for index, series_name in enumerate(series_names, 1):
                with self._lock:
                    self._progress.current_series = series_name
                with SessionLocal() as db:
                    found = refresh_embedded_covers(db, series_name, cache_dir)
                with self._lock:
                    self._progress.processed = index
                    self._progress.covers_found += found
            with self._lock:
                self._progress.state = 'done'
                self._progress.current_series = ''
        except Exception:
            with self._lock:
                self._progress.state = 'error'
                self._progress.error = (
                    'Die Prüfung wurde unterbrochen. Bitte kontrolliere, ob das '
                    'Sammlungslaufwerk erreichbar ist, und starte sie erneut.'
                )


cover_scan_job = CoverScanJob()
