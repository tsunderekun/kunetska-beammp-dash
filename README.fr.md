[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | **Français** | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

Un tableau de bord Flask pour un serveur BeamMP et les mods `KunetskaEvents` pour les courses, le derby et les sphères. Le tableau de bord affiche l'état, l'alimentation, les logs, le chat, les cartes, l'heure et les mods. Le mod ajoute des tracés, des checkpoints, des mini-jeux et un leaderboard dans le HUD.

Le tableau de bord est prévu pour un réseau local et protégé par connexion : comptes Linux via PAM et utilisateurs locaux optionnels avec rôles. Le port `8080` n'a pas besoin d'être exposé.

Version actuelle : `v1.1.82` — format anneau avec tours et HUD de tour, ghosting temporaire de 5 secondes, démarrage automatique optionnel du calendrier, opacité du HUD et position de la barre de capacités, séparation opérateur/admin et panneau mobile pour état, courses et logs. Changements et mise à jour : [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

Cette page est une traduction communautaire. La documentation anglaise fait référence.

![État du serveur](docs/screenshots/status.png)

## Démarrage rapide

Si BeamMP Server est déjà installé :

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation depuis zéro, PAM, variables d'environnement et mise à jour : [docs/en/installation.md](docs/en/installation.md).

Après l'installation, le tableau de bord s'ouvre sur `http://<ip-du-serveur>:8080`. Les comptes système se connectent via PAM. Un admin peut aussi créer des utilisateurs locaux avec rôles : Système → Accès → Utilisateurs.

## Documentation

| Section | Contenu |
|---|---|
| [Installation](docs/en/installation.md) | Prérequis, installation, PAM, variables d'environnement, mise à jour |
| [Docker](docs/en/docker.md) | BeamMP et le tableau de bord dans un conteneur |
| [Tableau de bord web](docs/en/dashboard.md) | État, alimentation, logs, chat, cartes, heure, mods, radars |
| [Courses, derby et sphères](docs/en/events.md) | Modes, parc de voitures, checkpoints, arrivée, réparation, sphères, mini-jeux |
| [Mod client et HUD](docs/en/client-mod.md) | Leaderboard, musique, boost, vote, LuaJIT |
| [Commandes en jeu](docs/en/commands.md) | Commandes de chat pour courses, radars et mini-jeux |
| [Audit UI](docs/en/ui-audit.md) | Vérification Playwright de la mise en page et de l'accessibilité |
| [Roadmap](docs/en/roadmap.md) | P0–P3 : stack propre, priorités et ce que nous ne faisons pas |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Format anneau, ghosting, démarrage auto du calendrier, panneau mobile |

## Important

- Ne publie pas `8080` sur internet sans TLS et proxy.
- Après une mise à jour du mod client, redémarre `beammp` et demande aux joueurs de se reconnecter.
- Le Lua client a des limites LuaJIT : 200 `local` de premier niveau et 60 upvalues par fonction. Détails : [docs/en/client-mod.md](docs/en/client-mod.md).

## Licence

MIT. Le code peut être repris, modifié et réutilisé dans tes projets si le copyright et le texte de la licence sont conservés. Texte complet : [LICENSE](LICENSE).
