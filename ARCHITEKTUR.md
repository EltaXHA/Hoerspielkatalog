# Architektur

## Überblick

Die lokale FastAPI-Anwendung rendert HTML mit Jinja2. Routen verwenden kurzlebige SQLAlchemy-Sitzungen; SQLite speichert Referenz-, Import- und Sammlungsdaten. Die Anwendung benötigt für den normalen Betrieb keinen externen Dienst.

## Datenmodell

- `Series`: erkannte Serie
- `Episode`: konkrete Veröffentlichung/Folge (der historische Tabellenname bleibt zur Datenkompatibilität bestehen)
- `Track`: importierte Audiodatei
- `MediaItem`: privater Besitzstatus je Medium
- `Cover`: gefundene Coverdatei und Herkunft
- `LearningRule`: bestätigte Normalisierungsregel
- `ReferenceEpisode`: getrennte offizielle Referenzinformation
- `ImportRun`: protokollierter Importlauf

## Import-Pipeline

`app/importers/pipeline.py` orchestriert einen Import, ohne Fachlogik zu duplizieren:

1. Der Parser dekodiert und analysiert Pfade.
2. `learning_rules.py` normalisiert bestätigte Werte.
3. `series.py` ermittelt oder erzeugt Serien.
4. `releases.py` gruppiert Dateien zu Veröffentlichungen.
5. `tracks.py` legt eindeutige Tracks an.
6. `covers.py` aktualisiert lokale Coverpfade.

Ein zweiter Import derselben Liste ist idempotent: bereits bekannte Pfade werden übersprungen. Die Transaktion wird erst nach vollständiger Verarbeitung bestätigt.

Vor jedem Import erzeugt die Anwendung eine schreibgeschützte Vorschau. Die hochgeladene Liste liegt
maximal 30 Minuten in einem prozesslokalen Arbeitsspeicher und wird nach Bestätigung oder Abbruch entfernt.
Die konfigurierbare Sammlungswurzel begrenzt den Zugriff auf lokale Coverdateien.

## Referenzabgleich

`app/reference_catalog.py` importiert offizielle CSV-Folgenlisten idempotent in `reference_episodes`.
Der Abgleich liest private und offizielle Daten, verändert den privaten Bestand aber nicht. Primär wird
über Serienname und Folgennummer verglichen; Einträge ohne Nummer werden über ihren Titel zugeordnet.

## Dublettenreparatur

Bestehende Trackpfade werden mit dem aktuellen Parser erneut analysiert. Nur mehrere Episode-Zeilen,
die auf denselben strukturellen Quellschlüssel abgebildet werden, erscheinen als sichere Vorschläge.
Einzel- und Stapelzusammenführungen erhalten Tracks, Sammlerstatus und Medienangaben. Vor jedem Stapel
wird über die SQLite-Backup-API eine konsistente lokale Datenbanksicherung erzeugt.

## Grenzen von Milestone 1

Lernregeln besitzen bereits ein persistentes Modell und eine deterministische Anwendung. Ihre Pflege über die Oberfläche und komplexe Musterregeln folgen erst nach einem überprüfbaren Korrektur-Workflow. Referenzdaten bleiben bewusst getrennt von privaten Besitzinformationen.
