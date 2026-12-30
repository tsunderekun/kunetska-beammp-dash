[English](README.md) | [Русский](README.ru.md) | **Deutsch** | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Version](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![License](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)

Ein selbst gehostetes Web-Dashboard und eine Renn-Event-Mod-Suite für BeamMP-Server in BeamNG.drive: Serverstatus und Energie, Logs und Chat, Karten und Tageszeit, Rennkonfigurationen und Kalender, Streckenbibliothek, RBAC und Benachrichtigungen sowie die Server- und Client-Mods `KunetskaEvents` für Rennen, Derby, Sphären und Duelle.

Das Dashboard ist für ein lokales Netz gedacht und durch Login geschützt: Linux-PAM-Konten und optionale lokale Dashboard-Benutzer mit Rollen. Port `8080` sollte nicht ohne TLS und Reverse-Proxy ins Internet veröffentlicht werden.

## Funktionen

- **Web-Dashboard:** Status und Energie, Logs und Konsole, Chat, Karten und Tageszeit, Historie, Saisons, Analytik und Telemetrie, Module und Mods, Moderation, Backups, Benachrichtigungen, Prometheus `/metrics`, Rollen und Zugriff. Zehn Themes mit BeamNG Classic als Standard, eigenes Panel-Logo und mobile Ansicht.
- **Server-Mod:** Formate `sprint`, `rally`, `ring`, `drag`, `derby` und `heat_final`, einheitliche Rennkonfigurationen und Kalender-Snapshots, Rennvorschläge per Konfiguration, Streckenprüfung vor dem Countdown, Checkpoints, Ready-Check, Ghosting, Reparatur und DNF, Sphären und Klassenfähigkeiten, Duelle, Streckenbewertung, Strecken-Cache und Zeitsynchronisation.
- **Fahrzeugwahl und HUD:** `car_pick_mode` mit `random`, `player` und `vote`, HUD-Fahrzeugwahl mit festen Konfigurationen, Vorschauen, Leistungsklasse und zwei Statistikzeilen, Live-Abstimmung mit Tiebreak, Leaderboard, Ergebnis- und Streckenauswahl, Musik, Boost, Wiederherstellung, Fähigkeiten und Markierungen.
- **Solo-Missionen:** Der HUD-Bildschirm „Arbeit“ startet Taxi- und Lieferaufträge auf einem gemeinsamen Auftragsmarkt (bis zu drei schrittweise eintreffende Angebote, Annahme per Auftrags-ID), mit kartenbezogener Routenbibliothek, Arbeitseinstellungen im Dashboard (Fahrzeugklassen, Timeouts, Klassen-Overrides für Mods), Tarifen nach Motorleistung, 5-Sterne-Bewertung, Fahrgast-Dummy, lokalem Fahrerradio und GPS-Route mit Zielmarker. Der Tab „Arbeit“ im Dashboard zeigt Zusammenfassung, letzte Missionen und Top-Fahrer; der Schalter ist allein das Modul `missions` im Tab „Module & Plugins“.
- **Optionale Musik:** Die Rennmusik ist ein optionales Panel-Modul (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Mit `KUNETSKA_AUDIO=0` oder ohne `audio_module.py` läuft der Rest des Panels weiter und `/api/audio/*` antwortet mit 404.

## Schnellstart

Wenn BeamMP Server bereits auf Linux installiert ist (Debian/Ubuntu-Installer nutzen `apt-get`, `systemd` und `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation von null, PAM, Umgebungsvariablen und Updates: [docs/en/installation.md](docs/en/installation.md). Docker: [docs/en/docker.md](docs/en/docker.md).

Danach öffnet das Dashboard unter `http://<server-ip>:8080`. Linux-Konten melden sich über PAM an; Administratoren können zusätzliche lokale Panel-Benutzer mit Rollen anlegen.

## Dokumentation

- [Dokumentationsindex](docs/README.md) — Benutzerhandbücher, Entwicklernotizen, Architektur und Verträge.
- [Installation](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Web-Dashboard](docs/en/dashboard.md)
- [Rennen, Derby und Sphären](docs/en/events.md) · [Client-Mod und HUD](docs/en/client-mod.md) · [Befehle im Spiel](docs/en/commands.md)
- [Benachrichtigungen](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [UI-Audit](docs/en/ui-audit.md) · [Game-Smoke-Test](docs/en/game-smoke.md)
- [Release v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

Die englische Dokumentation ist maßgeblich; Architektur und Verträge sind nur auf Russisch verfügbar. Dies ist eine gekürzte Community-Übersetzung.

## Mitwirken und Sicherheit

Beiträge sind willkommen: siehe [CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte privat gemäß [SECURITY.md](SECURITY.md) melden. Die vollständige Historie steht in [CHANGELOG.md](CHANGELOG.md).

## Lizenz

MIT, siehe [LICENSE](LICENSE).
