# Hörspielarchiv auf der Synology DS224+

Diese Variante führt das Hörspielarchiv im Synology **Container Manager** aus. Die Audiodateien werden
standardmäßig nur lesbar eingebunden. Datenbank und erzeugte Cover liegen getrennt unter
`/volume1/docker/hoerspielarchiv/data`.

## 1. Ordner vorbereiten

In der File Station anlegen:

- `/volume1/docker/hoerspielarchiv/app`
- `/volume1/docker/hoerspielarchiv/data`
- `/volume1/docker/hoerspielarchiv/data/private_covers`
- `/volume1/docker/hoerspielarchiv/data/manual_covers`

Der Benutzer, unter dem Container Manager arbeitet, benötigt Schreibrechte für diesen Datenordner und
Leserechte für den Hörspielordner.

## 2. Bestehende private Daten übernehmen

Vor dem Kopieren das Hörspielarchiv unter Windows beenden.

1. `hoerspielkatalog.db` nach `/volume1/docker/hoerspielarchiv/data/hoerspielkatalog.db` kopieren.
2. Den Inhalt des lokalen Ordners `private_covers` nach
   `/volume1/docker/hoerspielarchiv/data/private_covers` kopieren.
3. Keine MP3-Dateien verschieben oder umbenennen.

Die Anwendung übersetzt die vorhandenen Datenbankpfade `Z:\...` im Container automatisch nach
`/collection/...`. Medienstatus, Korrekturen und Coverzuordnungen bleiben dadurch erhalten.

## 3. Projekt konfigurieren

Für diese DiskStation ist der bestätigte Sammlungsordner bereits in `compose.synology.yaml` eingetragen:
`/volume2/music/Hörspiele_Hörbücher/Hörspiele`. Die Docker-Daten verbleiben getrennt unter
`/volume1/docker/hoerspielarchiv/data`. `compose.nas.yaml` und `.env.nas.example` bleiben als
allgemeine, übertragbare Vorlage erhalten.

## 4. Container Manager

1. Das vorbereitete ZIP-Paket in `/volume1/docker/hoerspielarchiv/app` entpacken.
2. Im Container Manager ein neues Projekt mit dem Pfad dieses `app`-Ordners erstellen.
3. Als Compose-Datei `compose.synology.yaml` verwenden.
4. Projekt erstellen und starten.
5. Im Heimnetz `http://IP-DER-DISKSTATION:8000` öffnen.

## Sicherheit und Daten

- Der Hörspielordner ist mit `:ro` nur lesbar eingebunden.
- Heruntergeladene manuelle Cover werden im NAS-Betrieb unter `manual_covers` gespeichert.
- Aus ID3-Tags extrahierte Bilder liegen unter `private_covers`.
- Diese privaten Verzeichnisse und die SQLite-Datenbank werden nicht in Git aufgenommen.
- Port 8000 nicht im Router ins Internet weiterleiten. Für externen Zugriff wird später Tailscale verwendet.

## Sicherer Handy-Zugriff mit Tailscale

Für den Zugriff von unterwegs wird Tailscale direkt als Synology-Paket installiert. Der Container bleibt
unverändert und Port 8000 wird **nicht** im Router freigegeben.

1. Im DSM das **Paket-Zentrum** öffnen, nach **Tailscale** suchen und das offizielle Paket installieren.
2. Tailscale öffnen, **Anmelden** wählen und die DiskStation mit dem eigenen Tailscale-Konto verbinden.
3. Auf dem Smartphone die Tailscale-App aus dem App Store beziehungsweise Play Store installieren und
   mit demselben Konto anmelden.
4. In der Tailscale-Geräteliste die IP-Adresse der DiskStation ablesen. Sie beginnt üblicherweise mit
   `100.`.
5. Im Browser des Smartphones `http://TAILSCALE-IP:8000` öffnen, beispielsweise
   `http://100.80.40.20:8000`.
6. Optional die geöffnete Seite über die Browserfunktion **Zum Home-Bildschirm** ablegen. Sie verhält sich
   dann im Alltag beinahe wie eine App.

Für diesen eingehenden Zugriff auf das Hörspielarchiv ist unter DSM 7 keine zusätzliche TUN-Aufgabe
erforderlich. Falls die Synology-Firewall aktiv ist, muss TCP-Port 8000 für das Tailscale-Netz
`100.64.0.0/10` zugelassen werden. Die Freigabe darf nicht als Router-Portweiterleitung eingerichtet
werden.

## Öffentlicher HTTPS-Zugriff mit Funnel

**Funnel erst aktivieren, nachdem unter `Zugang` ein Administratorkonto eingerichtet und die Abmeldung
erfolgreich getestet wurde.** Funnel macht die Anmeldeseite öffentlich im Internet. Ohne aktivierten
Zugang wäre auch die gesamte Archivverwaltung öffentlich erreichbar.

Nach der Zugangseinrichtung kann Funnel auf der DiskStation als dauerhaft laufender HTTPS-Proxy auf den
lokalen Container-Port 8000 zeigen:

```text
/var/packages/Tailscale/target/bin/tailscale funnel --bg http://127.0.0.1:8000
```

Tailscale zeigt danach die persönliche `https://…ts.net`-Adresse an. Nur diese HTTPS-Adresse als
Lesezeichen verwenden. Der Router benötigt weiterhin keine Portweiterleitung. Mit folgendem Aufruf lässt
sich der öffentliche Zugang jederzeit wieder vollständig abschalten:

```text
/var/packages/Tailscale/target/bin/tailscale funnel reset
```

## Sicherung

Für eine vollständige Sicherung genügen:

- `/volume1/docker/hoerspielarchiv/data/hoerspielkatalog.db`
- `/volume1/docker/hoerspielarchiv/data/private_covers`
- `/volume1/docker/hoerspielarchiv/data/manual_covers`

Die eigentliche Hörspielsammlung bleibt davon getrennt und wird über die normale NAS-Sicherung geschützt.
