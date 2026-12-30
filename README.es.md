[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | **Español** | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Versión](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![Licencia](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)

Un panel web autoalojado y una suite de mods de eventos de carreras para servidores de BeamMP en BeamNG.drive: estado y energía del servidor, logs y chat, mapas y hora del día, configuraciones de carrera y calendario, biblioteca de trazados, RBAC y notificaciones, además de los mods de servidor y cliente `KunetskaEvents` para carreras, derbi, esferas y duelos.

El panel está pensado para una red local y protegido con inicio de sesión: cuentas Linux por PAM y usuarios locales opcionales del panel con roles. No publiques el puerto `8080` en internet sin TLS y un proxy inverso.

## Funciones

- **Panel web:** estado y energía, logs y consola, chat, mapas y hora, historial, temporadas, analítica y telemetría, módulos y mods, moderación, copias de seguridad, notificaciones, Prometheus `/metrics`, roles y acceso. Diez temas con BeamNG Classic por defecto, logotipo propio y diseño móvil.
- **Mod de servidor:** formatos `sprint`, `rally`, `ring`, `drag`, `derby` y `heat_final`, configuraciones de carrera unificadas y calendario, propuestas de carrera por configuración, validación de trazado antes de la cuenta atrás, checkpoints, ready-check, ghosting, reparación y DNF, esferas y habilidades por clase, duelos, valoración de trazados, caché de trazados y sincronización horaria.
- **Elección de coche y HUD:** `car_pick_mode` con `random`, `player` y `vote`, selector de coche en el HUD con configuración fija, vistas previas, clase de potencia y dos filas de estadísticas, votación en vivo con desempate, leaderboard, selectores de resultados y trazados, música, boost, recuperación, habilidades y marcadores.
- **Misiones en solitario:** la pantalla «Trabajo» del HUD lanza encargos de taxi y reparto en un mercado compartido (hasta tres ofertas que llegan poco a poco, aceptadas por id de pedido), con biblioteca de rutas ligada al mapa, ajustes de Trabajo en el panel (clases de vehículo, tiempos límite, overrides de clases de mods), tarifas según la potencia, valoración de 5 estrellas, maniquí de pasajero, radio local del conductor y ruta GPS con marcador de destino. La pestaña «Trabajo» del panel muestra el resumen, los últimos encargos y los mejores conductores; el único interruptor es el módulo `missions` en la pestaña «Módulos y plugins».
- **Música opcional:** la música de carreras es un módulo opcional del panel (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Con `KUNETSKA_AUDIO=0` o sin `audio_module.py` el resto del panel sigue funcionando y `/api/audio/*` devuelve 404.

## Inicio rápido

Si BeamMP Server ya está instalado en Linux (los instaladores de Debian/Ubuntu usan `apt-get`, `systemd` y `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalación desde cero, PAM, variables de entorno y actualización: [docs/en/installation.md](docs/en/installation.md). Docker: [docs/en/docker.md](docs/en/docker.md).

Después de instalar, el panel abre en `http://<server-ip>:8080`. Las cuentas Linux entran por PAM; un administrador puede crear usuarios locales del panel con roles.

## Documentación

- [Índice de documentación](docs/README.md) — guías de usuario, notas de desarrollo, arquitectura y contratos.
- [Instalación](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Panel web](docs/en/dashboard.md)
- [Carreras, derbi y esferas](docs/en/events.md) · [Mod de cliente y HUD](docs/en/client-mod.md) · [Comandos en el juego](docs/en/commands.md)
- [Notificaciones](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [Auditoría UI](docs/en/ui-audit.md) · [Smoke test en juego](docs/en/game-smoke.md)
- [Notas de la versión v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

La documentación en inglés es la canónica; la arquitectura y los contratos solo están en ruso. Esta es una traducción comunitaria abreviada.

## Contribuir y seguridad

Las contribuciones son bienvenidas: consulta [CONTRIBUTING.md](CONTRIBUTING.md). Informa vulnerabilidades en privado según [SECURITY.md](SECURITY.md). El historial completo está en [CHANGELOG.md](CHANGELOG.md).

## Licencia

MIT, consulta [LICENSE](LICENSE).
