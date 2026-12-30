[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | **Français** | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Version](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![Licence](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)

Un tableau de bord web auto-hébergé et une suite de mods d'événements de course pour des serveurs BeamMP dans BeamNG.drive : état et alimentation du serveur, logs et chat, cartes et heure du jour, configurations de course et calendrier, bibliothèque de tracés, RBAC et notifications, ainsi que les mods serveur et client `KunetskaEvents` pour les courses, le derby, les sphères et les duels.

Le tableau de bord est prévu pour un réseau local et protégé par connexion : comptes Linux via PAM et utilisateurs locaux optionnels avec rôles. Ne publiez pas le port `8080` sur Internet sans TLS et proxy inverse.

## Fonctionnalités

- **Tableau de bord web :** état et alimentation, logs et console, chat, cartes et heure, historique, saisons, analytique et télémétrie, modules et mods, modération, sauvegardes, notifications, Prometheus `/metrics`, rôles et accès. Dix thèmes avec BeamNG Classic par défaut, logo personnalisé et affichage mobile.
- **Mod serveur :** formats `sprint`, `rally`, `ring`, `drag`, `derby` et `heat_final`, configurations de course unifiées et calendrier, propositions de course par configuration, validation du tracé avant le compte à rebours, checkpoints, ready-check, ghosting, réparation et DNF, sphères et capacités de classe, duels, notation des tracés, cache des tracés et synchronisation de l'heure.
- **Choix de voiture et HUD :** `car_pick_mode` avec `random`, `player` et `vote`, sélecteur de voiture dans le HUD avec configuration fixe, aperçus, classe de puissance et deux lignes de statistiques, vote en direct avec départage, leaderboard, sélecteurs de résultats et de tracés, musique, boost, récupération, capacités et marqueurs.
- **Missions solo :** l'écran « Travail » du HUD lance des courses de taxi et de livraison sur un marché partagé (jusqu'à trois offres arrivant progressivement, acceptées par identifiant de commande), avec une bibliothèque d'itinéraires liée à la carte, des réglages Travail dans le panneau (classes de véhicules, délais, surcharges de classes de mods), des tarifs selon la puissance, une note sur 5 étoiles, un mannequin passager, une radio locale du chauffeur et un itinéraire GPS avec marqueur de destination. L'onglet « Travail » du panneau affiche le résumé, les dernières missions et les meilleurs chauffeurs ; le seul interrupteur est le module `missions` dans l'onglet « Modules et plugins ».
- **Musique optionnelle :** la musique de course est un module optionnel du panneau (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Avec `KUNETSKA_AUDIO=0` ou sans `audio_module.py`, le reste du panneau fonctionne et `/api/audio/*` répond 404.

## Démarrage rapide

Si BeamMP Server est déjà installé sous Linux (les installateurs Debian/Ubuntu utilisent `apt-get`, `systemd` et `screen`) :

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation depuis zéro, PAM, variables d'environnement et mise à jour : [docs/en/installation.md](docs/en/installation.md). Docker : [docs/en/docker.md](docs/en/docker.md).

Après l'installation, le panneau s'ouvre sur `http://<server-ip>:8080`. Les comptes Linux se connectent via PAM ; un administrateur peut créer des utilisateurs locaux du panneau avec des rôles.

## Documentation

- [Index de la documentation](docs/README.md) — guides utilisateur, notes de développement, architecture et contrats.
- [Installation](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Tableau de bord web](docs/en/dashboard.md)
- [Courses, derby et sphères](docs/en/events.md) · [Mod client et HUD](docs/en/client-mod.md) · [Commandes en jeu](docs/en/commands.md)
- [Notifications](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [Audit UI](docs/en/ui-audit.md) · [Smoke test en jeu](docs/en/game-smoke.md)
- [Notes de version v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

La documentation anglaise fait référence ; l'architecture et les contrats sont uniquement en russe. Ceci est une traduction communautaire abrégée.

## Contribution et sécurité

Les contributions sont bienvenues : voir [CONTRIBUTING.md](CONTRIBUTING.md). Signalez les vulnérabilités en privé selon [SECURITY.md](SECURITY.md). L'historique complet est dans [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT, voir [LICENSE](LICENSE).
