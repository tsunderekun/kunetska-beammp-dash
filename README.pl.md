[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | **Polski**

# Kunetska BeamMP Dashboard & Kunetska Race

[![Wersja](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![Licencja](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Panel Flask dla serwera BeamMP i mody `KunetskaEvents` do wyścigów, derby i sfer. Panel pokazuje status, zasilanie, logi, czat, mapy, czas i mody. Mod dodaje trasy, checkpointy, minigry i leaderboard w HUD.

Panel jest przeznaczony do sieci lokalnej i zabezpieczony logowaniem: konta Linux przez PAM oraz opcjonalni lokalni użytkownicy z rolami. Portu `8080` nie trzeba publikować na zewnątrz.

Bieżąca wersja: `v1.8.5` — tryb wyboru samochodu `vote` oraz fala stabilizacji (klasa mocy i dwa rzędy statystyk w HUD, czytelne karty wyboru, zabezpieczenia zdarzeń serwera i zamrożony `car_pick_mode`, niezawodna kolejka poleceń i rotacja dziennika, CSP i utwardzenie bezpieczeństwa panelu, odświeżony interfejs i zrzuty ekranu). Zmiany i aktualizacja: [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

To tłumaczenie społeczności. Dokumentacja angielska jest kanoniczna.

![Status serwera](docs/screenshots/status.png)

## Szybki start

Jeśli BeamMP Server jest już zainstalowany:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalacja od zera, PAM, zmienne środowiskowe i aktualizacja: [docs/en/installation.md](docs/en/installation.md).

Po instalacji panel otwiera się pod `http://<ip-serwera>:8080`. Konta systemowe logują się przez PAM. Admin może też tworzyć lokalnych użytkowników z rolami: System → Dostęp → Użytkownicy.

## Dokumentacja

| Sekcja | Zawartość |
|---|---|
| [Instalacja](docs/en/installation.md) | Wymagania, instalacja, PAM, zmienne środowiskowe, aktualizacja |
| [Docker](docs/en/docker.md) | BeamMP i panel w jednym kontenerze |
| [Panel webowy](docs/en/dashboard.md) | Status, zasilanie, logi, czat, mapy, czas, mody, telemetria |
| [Wyścigi, derby i sfery](docs/en/events.md) | Tryby, pula aut, checkpointy, meta, naprawa, sfery, minigry |
| [Mod klienta i HUD](docs/en/client-mod.md) | Leaderboard, muzyka, boost, głosowanie, LuaJIT |
| [Komendy w grze](docs/en/commands.md) | Komendy czatu do wyścigów i minigier |
| [Audyt UI](docs/en/ui-audit.md) | Sprawdzenie Playwright układu i dostępności |
| [Roadmap](docs/en/roadmap.md) | P0–P3: własny stack, priorytety i czego nie budujemy |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Ujednolicone konfiguracje wyścigów i propozycje według konfiguracji |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | FPS Dynasty i głośność ścieżek wydarzeń |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Wspólna trasa pętli i niezawodne checkpointy |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Checkpointy toru od startu z pola |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Kierunek mety drag, strefa wyhamowania rajdu i wybór toru |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Kierunek mety w pojedynku i poprawka zawieszonego pojedynku |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Normalizacja jednostronnych grafów map dla toru/rajdu |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Selektory toru/rajdu na mapach parków, zapełnianie biblioteki tras |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | Podział backendu P0, poprawki instalatora/Dockera, porządki w grafie |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Pływający czat, nazwane trasy, paleta HUD, porządki, nowe zrzuty |

## Ważne

- Nie publikuj `8080` w internecie bez TLS i proxy.
- Po aktualizacji moda klienta zrestartuj `beammp` i poproś graczy o ponowne połączenie.
- Lua klienta ma limity LuaJIT: 200 `local` najwyższego poziomu i 60 upvalue na funkcję. Szczegóły: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licencja

MIT. Kod można brać, zmieniać i używać we własnych projektach, jeśli zostaną zachowane copyright i tekst licencji. Pełny tekst: [LICENSE](LICENSE).
