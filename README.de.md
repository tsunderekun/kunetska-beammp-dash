[English](README.md) | [Русский](README.ru.md) | **Deutsch** | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

Ein Flask-Dashboard für einen BeamMP-Server und die Mods `KunetskaEvents` für Rennen, Derby und Sphären. Das Dashboard zeigt Status, Energie, Logs, Chat, Karten, Zeit und Mods. Der Mod bringt Strecken, Checkpoints, Mini-Spiele und ein HUD-Leaderboard.

Das Dashboard ist für ein lokales Netz gedacht und durch Login geschützt: Linux-PAM-Konten plus optionale lokale Dashboard-Benutzer mit Rollen. Port `8080` muss nicht nach außen veröffentlicht werden.

Aktuelle Version: `v1.1.82` — Ring-Format mit Runden und Runden-HUD, temporäres 5-Sekunden-Ghosting, Opt-in-Auto-Start des Kalenders, HUD-Deckkraft und Position der Fähigkeitsleiste, Trennung von Operator/Admin und mobiles Panel für Status, Rennen und Logs. Änderungen und Update: [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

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
| [Web-Dashboard](docs/en/dashboard.md) | Status, Energie, Logs, Chat, Karten, Zeit, Mods, Radars |
| [Rennen, Derby und Sphären](docs/en/events.md) | Modi, Fuhrpark, Checkpoints, Ziel, Reparatur, Sphären, Mini-Spiele |
| [Client-Mod und HUD](docs/en/client-mod.md) | Leaderboard, Musik, Boost, Abstimmung, LuaJIT |
| [Befehle im Spiel](docs/en/commands.md) | Chat-Befehle für Rennen, Radars und Mini-Spiele |
| [UI-Audit](docs/en/ui-audit.md) | Playwright-Prüfung von Layout und Barrierefreiheit |
| [Roadmap](docs/en/roadmap.md) | P0–P3: eigener Stack, Prioritäten, was wir nicht bauen |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Ring-Format, Ghosting, Kalender-Auto-Start, mobiles Panel |

## Wichtig

- `8080` nicht ohne TLS und Proxy ins Internet stellen.
- Nach einem Client-Update `beammp` neu starten und Spieler neu verbinden lassen.
- Client-Lua hat LuaJIT-Grenzen: 200 Top-Level-`local` und 60 Upvalues pro Funktion. Details: [docs/en/client-mod.md](docs/en/client-mod.md).

## Lizenz

MIT. Der Code darf übernommen, geändert und in eigenen Projekten genutzt werden, solange Copyright und Lizenztext bleiben. Volltext: [LICENSE](LICENSE).
