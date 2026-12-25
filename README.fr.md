[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | **Français** | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Version](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![Licence](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Un tableau de bord Flask pour un serveur BeamMP et les mods `KunetskaEvents` pour les courses, le derby et les sphères. Le tableau de bord affiche l'état, l'alimentation, les logs, le chat, les cartes, l'heure et les mods. Le mod ajoute des tracés, des checkpoints, des mini-jeux et un leaderboard dans le HUD.

Le tableau de bord est prévu pour un réseau local et protégé par connexion : comptes Linux via PAM et utilisateurs locaux optionnels avec rôles. Le port `8080` n'a pas besoin d'être exposé.

Version actuelle : `v1.8.5` — le mode de choix de voiture `vote` et une vague de stabilisation (classe de puissance et deux rangées de statistiques dans le HUD, cartes de sélection lisibles, protections des événements serveur et `car_pick_mode` figé, file de commandes et rotation du journal fiables, CSP et renforcement de la sécurité du panneau, interface et captures rafraîchies). Changements et mise à jour : [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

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
| [Tableau de bord web](docs/en/dashboard.md) | État, alimentation, logs, chat, cartes, heure, mods, télémétrie |
| [Courses, derby et sphères](docs/en/events.md) | Modes, parc de voitures, checkpoints, arrivée, réparation, sphères, mini-jeux |
| [Mod client et HUD](docs/en/client-mod.md) | Leaderboard, musique, boost, vote, LuaJIT |
| [Commandes en jeu](docs/en/commands.md) | Commandes de chat pour courses et mini-jeux |
| [Audit UI](docs/en/ui-audit.md) | Vérification Playwright de la mise en page et de l'accessibilité |
| [Roadmap](docs/en/roadmap.md) | P0–P3 : stack propre, priorités et ce que nous ne faisons pas |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Configurations de course unifiées et propositions par configuration |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | FPS de Dynasty et volume des pistes d'événement |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Tracé de circuit partagé et checkpoints fiables |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Checkpoints de circuit depuis la grille de départ |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Direction d'arrivée en drag, dégagement rallye et sélecteur de circuit |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Direction d'arrivée en duel et correctif de duel bloqué |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Normalisation des graphes de carte unilatéraux pour circuit/rallye |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Sélecteurs circuit/rallye sur cartes de parc, remplissage de la bibliothèque de pistes |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | Découpage du backend P0, correctifs installateur/Docker, nettoyage du graphe |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Chat flottant, tracés nommés, palette du HUD, nettoyage, nouvelles captures |

## Important

- Ne publie pas `8080` sur internet sans TLS et proxy.
- Après une mise à jour du mod client, redémarre `beammp` et demande aux joueurs de se reconnecter.
- Le Lua client a des limites LuaJIT : 200 `local` de premier niveau et 60 upvalues par fonction. Détails : [docs/en/client-mod.md](docs/en/client-mod.md).

## Licence

MIT. Le code peut être repris, modifié et réutilisé dans tes projets si le copyright et le texte de la licence sont conservés. Texte complet : [LICENSE](LICENSE).
