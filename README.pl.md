[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | **Polski**

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Wersja](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![Licencja](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)

Samodzielnie hostowany panel webowy i pakiet modów wyścigowych dla serwerów BeamMP w BeamNG.drive: status i zasilanie serwera, logi i czat, mapy i pora dnia, konfiguracje wyścigów i kalendarz, biblioteka tras, RBAC i powiadomienia oraz mody serwera i klienta `KunetskaEvents` do wyścigów, derby, sfer i pojedynków.

Panel jest przeznaczony do sieci lokalnej i zabezpieczony logowaniem: konta Linux przez PAM oraz opcjonalni lokalni użytkownicy panelu z rolami. Nie publikuj portu `8080` w internecie bez TLS i reverse proxy.

## Funkcje

- **Panel webowy:** status i zasilanie, logi i konsola, czat, mapy i czas, historia, sezony, analityka i telemetria, moduły i mody, moderacja, kopie zapasowe, powiadomienia, Prometheus `/metrics`, role i dostęp. Dziesięć motywów z BeamNG Classic domyślnie, własne logo panelu i widok mobilny.
- **Mod serwera:** formaty `sprint`, `rally`, `ring`, `drag`, `derby` i `heat_final`, ujednolicone konfiguracje wyścigów i kalendarz, propozycje wyścigu według konfiguracji, walidacja trasy przed odliczaniem, checkpointy, ready-check, ghosting, naprawa i DNF, sfery i zdolności klasowe, pojedynki, oceny tras, cache tras i synchronizacja czasu.
- **Wybór samochodu i HUD:** `car_pick_mode` z `random`, `player` i `vote`, wybór samochodu w HUD z ustaloną konfiguracją, podglądami, klasą mocy i dwoma rzędami statystyk, głosowanie na żywo z dogrywką, leaderboard, wybór wyników i tras, muzyka, boost, odzyskiwanie, zdolności i znaczniki.
- **Misje solo:** ekran „Praca” w HUD uruchamia zlecenia taksówki i dostawy na wspólnym rynku (do trzech ofert pojawiających się stopniowo, przyjmowanych po identyfikatorze zlecenia), z biblioteką tras powiązaną z mapą, ustawieniami Pracy w panelu (klasy pojazdów, limity czasu, nadpisania klas modów), taryfami według mocy, oceną 5 gwiazdek, manekinem pasażera, lokalnym radiem kierowcy i trasą GPS ze znacznikiem celu. Zakładka „Praca” w panelu pokazuje podsumowanie, ostatnie zlecenia i najlepszych kierowców; jedynym przełącznikiem jest moduł `missions` w zakładce „Moduły i wtyczki”.
- **Opcjonalna muzyka:** muzyka wyścigów to opcjonalny moduł panelu (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Z `KUNETSKA_AUDIO=0` lub bez `audio_module.py` reszta panelu działa, a `/api/audio/*` zwraca 404.

## Szybki start

Jeśli BeamMP Server jest już zainstalowany na Linux (instalatory Debian/Ubuntu używają `apt-get`, `systemd` i `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalacja od zera, PAM, zmienne środowiskowe i aktualizacja: [docs/en/installation.md](docs/en/installation.md). Docker: [docs/en/docker.md](docs/en/docker.md).

Po instalacji panel otwiera się pod `http://<server-ip>:8080`. Konta Linux logują się przez PAM; administrator może utworzyć lokalnych użytkowników panelu z rolami.

## Dokumentacja

- [Indeks dokumentacji](docs/README.md) — poradniki użytkownika, notatki deweloperskie, architektura i kontrakty.
- [Instalacja](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Panel webowy](docs/en/dashboard.md)
- [Wyścigi, derby i sfery](docs/en/events.md) · [Mod klienta i HUD](docs/en/client-mod.md) · [Komendy w grze](docs/en/commands.md)
- [Powiadomienia](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [Audyt UI](docs/en/ui-audit.md) · [Smoke test w grze](docs/en/game-smoke.md)
- [Notatki wydania v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

Dokumentacja angielska jest kanoniczna; architektura i kontrakty są tylko po rosyjsku. To skrócone tłumaczenie społeczności.

## Współpraca i bezpieczeństwo

Wkład jest mile widziany: patrz [CONTRIBUTING.md](CONTRIBUTING.md). Luki bezpieczeństwa zgłaszaj prywatnie zgodnie z [SECURITY.md](SECURITY.md). Pełna historia jest w [CHANGELOG.md](CHANGELOG.md).

## Licencja

MIT, patrz [LICENSE](LICENSE).
