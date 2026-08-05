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

Unter Windows kann alternativ `start_windows.bat` verwendet werden. Das Skript startet immer direkt
mit `.venv\Scripts\python.exe` und ist damit unabhängig von einer eventuell bereits aktivierten Python-Umgebung.

## Import und lokale Einstellungen

Die Sammlungswurzel wird auf der Importseite konfiguriert und lokal in der bestehenden SQLite-Datenbank
gespeichert. Hochgeladene Verzeichnislisten werden zunächst nur im Arbeitsspeicher analysiert. Erst nach
einer ausdrücklichen Bestätigung schreibt der Import neue Datensätze. Korrektur- und Lernregeln für
Seriennamen und Folgentitel lassen sich über **Lernregeln** verwalten.

## Referenzkatalog

Unter **Referenzkatalog** können offizielle Folgenlisten als CSV zunächst sicher geprüft und danach
importiert werden. Benötigt werden die Spalten `Serie` und `Titel`; `Nummer`, `Verlag` und `Jahr` sind
optional. Referenzdaten bleiben von privaten Bestands- und Sammlungsinformationen getrennt. Die
Abgleichseite zeigt fehlende Referenzfolgen und mögliche Dubletten im privaten Bestand.

Unter **Dubletten** analysiert der verbesserte Parser bestehende Trackpfade erneut. Nur eindeutig zum
selben Folgenordner oder derselben nummerierten Mehrteilfolge gehörende Einträge werden zur manuellen
Zusammenführung angeboten. Tracks, Sammlerstatus und physische Medienangaben bleiben dabei erhalten.
Mehrere geprüfte Vorschläge können ausgewählt und gemeinsam verarbeitet werden. Unmittelbar davor
erzeugt die Anwendung automatisch eine konsistente Sicherung unter `backups/`; diese privaten
SQLite-Sicherungen werden nicht versioniert.

## Suche und Statistik

Die archivweite Suche findet Serien, Folgentitel und Folgennummern. Filter für gehört, Lieblingsfolge,
Wunschliste, Erkennungsstatus und Medium lassen sich kombinieren; große Treffermengen werden seitenweise
angezeigt. Die Statistikseite fasst Serien, Folgen, Tracks, Sammlerstatus und vorhandene Medien zusammen.

Die Bestands-Neuanalyse wendet verbesserte Erkennungsregeln auf bereits importierte Trackpfade an, ohne
einen erneuten Verzeichnisimport zu verlangen. Sie zeigt sichere Neuordnungen serienweise als Vorschau,
sperrt überlappende Gruppen und erstellt vor jeder bestätigten Verarbeitung ein SQLite-Backup. Nach der
Mehrtrack-Bereinigung kann sie außerdem getrennte Ausgabevarianten mit gleicher Folgennummer und sehr
ähnlichem Titel derselben logischen Folge zuordnen.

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

## Synology NAS

Für die DS224+ stehen ein `Dockerfile`, `compose.nas.yaml` und eine vorbereitete Konfiguration zur
Verfügung. Die vorhandene Windows-Datenbank kann übernommen werden; gespeicherte `Z:\`-Pfade werden im
Container auf den nur lesbar eingebundenen NAS-Sammlungsordner übersetzt. Die vollständige Anleitung steht
in [NAS_INSTALLATION.md](NAS_INSTALLATION.md).
