[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | **Polski**

# Kunetska BeamMP Dashboard & Kunetska Race

Panel Flask dla serwera BeamMP i mody `KunetskaEvents` do wyścigów, derby i sfer. Panel pokazuje status, zasilanie, logi, czat, mapy, czas i mody. Mod dodaje trasy, checkpointy, minigry i leaderboard w HUD.

Panel jest przeznaczony do sieci lokalnej i zabezpieczony logowaniem: konta Linux przez PAM oraz opcjonalni lokalni użytkownicy z rolami. Portu `8080` nie trzeba publikować na zewnątrz.

Bieżąca wersja: `v1.1.82` — format ring z okrążeniami i HUD okrążenia, tymczasowy 5-sekundowy ghosting, opcjonalny auto-start kalendarza, przezroczystość HUD i pozycja paska umiejętności, podział operator/admin i mobilny panel statusu, wyścigów i logów. Zmiany i aktualizacja: [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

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
| [Panel webowy](docs/en/dashboard.md) | Status, zasilanie, logi, czat, mapy, czas, mody, radary |
| [Wyścigi, derby i sfery](docs/en/events.md) | Tryby, pula aut, checkpointy, meta, naprawa, sfery, minigry |
| [Mod klienta i HUD](docs/en/client-mod.md) | Leaderboard, muzyka, boost, głosowanie, LuaJIT |
| [Komendy w grze](docs/en/commands.md) | Komendy czatu do wyścigów, radarów i minigier |
| [Audyt UI](docs/en/ui-audit.md) | Sprawdzenie Playwright układu i dostępności |
| [Roadmap](docs/en/roadmap.md) | P0–P3: własny stack, priorytety i czego nie budujemy |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Format ring, ghosting, auto-start kalendarza, panel mobilny |

## Ważne

- Nie publikuj `8080` w internecie bez TLS i proxy.
- Po aktualizacji moda klienta zrestartuj `beammp` i poproś graczy o ponowne połączenie.
- Lua klienta ma limity LuaJIT: 200 `local` najwyższego poziomu i 60 upvalue na funkcję. Szczegóły: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licencja

MIT. Kod można brać, zmieniać i używać we własnych projektach, jeśli zostaną zachowane copyright i tekst licencji. Pełny tekst: [LICENSE](LICENSE).
