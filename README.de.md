[English](README.md) | [Русский](README.ru.md) | **Deutsch** | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Version](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![License](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Ein Flask-Dashboard für einen BeamMP-Server und die Mods `KunetskaEvents` für Rennen, Derby und Sphären. Das Dashboard zeigt Status, Energie, Logs, Chat, Karten, Zeit und Mods. Der Mod bringt Strecken, Checkpoints, Mini-Spiele und ein HUD-Leaderboard.

Das Dashboard ist für ein lokales Netz gedacht und durch Login geschützt: Linux-PAM-Konten plus optionale lokale Dashboard-Benutzer mit Rollen. Port `8080` muss nicht nach außen veröffentlicht werden.

Aktuelle Version: `v1.8.5` — der Modus `vote` zur Fahrzeugwahl plus eine Stabilisierungswelle (Leistungsklasse und zwei Zeilen mit HUD-Werten, lesbare Auswahlkarten, Guards für Serverereignisse und eingefrorener `car_pick_mode`, zuverlässige Befehls-Warteschlange und Journal-Rotation, CSP und Sicherheits-Härtung der Konsole, aufgefrischte Oberfläche und Screenshots). Änderungen und Update: [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

Dies ist eine Übersetzung der Community. Die englische Dokumentation ist maßgeblich.

![Serverstatus](docs/screenshots/status.png)

## Schnellstart

Wenn BeamMP Server schon installiert ist:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation von null, PAM, Umgebungsvariablen und Updates: [docs/en/installation.md](docs/en/installation.md).

Danach öffnet das Dashboard unter `http://<server-ip>:8080`. Systemkonten melden sich über PAM an. Ein Admin kann zusätzlich lokale Benutzer mit Rollen anlegen: System → Zugriff → Benutzer.

## Dokumentation

| Abschnitt | Inhalt |
|---|---|
| [Installation](docs/en/installation.md) | Voraussetzungen, Installation, PAM, Umgebungsvariablen, Update |
| [Docker](docs/en/docker.md) | BeamMP und Dashboard in einem Container |
| [Web-Dashboard](docs/en/dashboard.md) | Status, Energie, Logs, Chat, Karten, Zeit, Mods, Telemetrie |
| [Rennen, Derby und Sphären](docs/en/events.md) | Modi, Fuhrpark, Checkpoints, Ziel, Reparatur, Sphären, Mini-Spiele |
| [Client-Mod und HUD](docs/en/client-mod.md) | Leaderboard, Musik, Boost, Abstimmung, LuaJIT |
| [Befehle im Spiel](docs/en/commands.md) | Chat-Befehle für Rennen und Mini-Spiele |
| [UI-Audit](docs/en/ui-audit.md) | Playwright-Prüfung von Layout und Barrierefreiheit |
| [Roadmap](docs/en/roadmap.md) | P0–P3: eigener Stack, Prioritäten, was wir nicht bauen |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Einheitliche Rennkonfigurationen und Vorschläge per Konfiguration |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | Dynasty-FPS und Lautstärke der Event-Tracks |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Gemeinsame Ring-Strecke und zuverlässige Checkpoints |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Ring-Checkpoints ab dem Grid-Start |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Drag-Finish-Richtung, Rallye-Auslauf und Ring-Picker |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Duell-Finish-Richtung und Fix für hängende Duelle |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Normalisierung einseitiger Kartengraphen für Ring/Rallye |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Ring-/Rallye-Picker auf Rennpark-Karten, Track-Bibliothek füllen |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | P0-Backend-Aufteilung, Installer-/Docker-Fixes, Graph-Aufräumen |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Schwebender Chat, benannte Strecken, HUD-Palette, Aufräumen, frische Screenshots |

## Wichtig

- `8080` nicht ohne TLS und Proxy ins Internet stellen.
- Nach einem Client-Update `beammp` neu starten und Spieler neu verbinden lassen.
- Client-Lua hat LuaJIT-Grenzen: 200 Top-Level-`local` und 60 Upvalues pro Funktion. Details: [docs/en/client-mod.md](docs/en/client-mod.md).

## Lizenz

MIT. Der Code darf übernommen, geändert und in eigenen Projekten genutzt werden, solange Copyright und Lizenztext bleiben. Volltext: [LICENSE](LICENSE).
