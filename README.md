# Hörspielarchiv

Hörspielarchiv ist eine lokale Webanwendung zur Verwaltung einer privaten Hörspielsammlung. Sie importiert vorhandene Verzeichnislisten, erkennt Serien, Veröffentlichungen, Tracks und Cover und speichert alle Daten lokal in SQLite.

## Voraussetzungen

- Python 3.12
- Windows 10/11 (andere Systeme funktionieren für Entwicklung und Tests ebenfalls)

## Installation und Start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Danach ist die Anwendung unter <http://127.0.0.1:8000> erreichbar. Beim ersten Start werden die SQLite-Tabellen automatisch angelegt.

## Tests

```powershell
python -m pytest
```

Die Datenbankdatei, Cover und private Verzeichnislisten werden nicht versioniert. Für Tests kann `HOERSPIELARCHIV_DATABASE_URL` auf eine separate SQLite-Datenbank gesetzt werden.

## Projektaufbau

- `app/main.py`: FastAPI-Routen und Weboberfläche
- `app/models.py`: SQLAlchemy-Datenmodell
- `app/database.py`: Datenbankverbindung
- `app/importers/`: Import-Pipeline mit getrennten Modulen
- `app/templates/`, `app/static/`: lokale Oberfläche
- `tests/`: Parser-, Import- und Anwendungstests

Siehe auch [VISION.md](VISION.md), [ROADMAP.md](ROADMAP.md) und [ARCHITEKTUR.md](ARCHITEKTUR.md).
