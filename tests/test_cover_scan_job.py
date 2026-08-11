import time

from app.cover_scan_job import CoverScanJob


def test_cover_scan_job_reports_progress_and_prevents_parallel_run(monkeypatch, tmp_path):
    calls = []

    def fake_refresh(db, series_name, cache_dir):
        calls.append(series_name)
        time.sleep(0.01)
        return 2

    monkeypatch.setattr('app.cover_scan_job.refresh_embedded_covers', fake_refresh)
    job = CoverScanJob()

    assert job.start(['A-Team', 'ALF'], tmp_path)
    assert not job.start(['Andere Serie'], tmp_path)
    for _ in range(100):
        if job.status()['state'] != 'running':
            break
        time.sleep(0.01)

    assert calls == ['A-Team', 'ALF']
    assert job.status() == {
        'state': 'done', 'total': 2, 'processed': 2, 'covers_found': 4,
        'current_series': '', 'error': '',
    }
