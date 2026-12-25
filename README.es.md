[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | **Español** | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Versión](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![Licencia](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Un panel Flask para un servidor BeamMP y los mods `KunetskaEvents` para carreras, derbi y esferas. El panel muestra estado, energía, logs, chat, mapas, hora y mods. El mod añade trazados, checkpoints, minijuegos y un leaderboard en el HUD.

El panel está pensado para una red local y protegido con inicio de sesión: cuentas Linux por PAM y usuarios locales opcionales con roles. No hace falta publicar el puerto `8080`.

Versión actual: `v1.8.5` — el modo de elección de coche `vote` más una ola de estabilización (clase de potencia y dos filas de estadísticas en el HUD, tarjetas de selección legibles, protecciones de eventos del servidor y `car_pick_mode` congelado, cola de comandos y rotación de diario fiables, CSP y endurecimiento de seguridad del panel, interfaz y capturas actualizadas). Cambios y actualización: [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

Esta es una traducción de la comunidad. La documentación en inglés es la canónica.

![Estado del servidor](docs/screenshots/status.png)

## Inicio rápido

Si BeamMP Server ya está instalado:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalación desde cero, PAM, variables de entorno y actualización: [docs/en/installation.md](docs/en/installation.md).

Después de instalar, el panel abre en `http://<ip-del-servidor>:8080`. Las cuentas del sistema entran mediante PAM. Un admin también puede crear usuarios locales con roles: Sistema → Acceso → Usuarios.

## Documentación

| Sección | Contenido |
|---|---|
| [Instalación](docs/en/installation.md) | Requisitos, instalación, PAM, variables de entorno, actualización |
| [Docker](docs/en/docker.md) | BeamMP y el panel en un contenedor |
| [Panel web](docs/en/dashboard.md) | Estado, energía, logs, chat, mapas, hora, mods, telemetría |
| [Carreras, derbi y esferas](docs/en/events.md) | Modos, parque de coches, checkpoints, meta, reparación, esferas, minijuegos |
| [Mod de cliente y HUD](docs/en/client-mod.md) | Leaderboard, música, boost, votación, LuaJIT |
| [Comandos en el juego](docs/en/commands.md) | Comandos de chat para carreras y minijuegos |
| [Auditoría UI](docs/en/ui-audit.md) | Comprobación Playwright de maquetación y accesibilidad |
| [Roadmap](docs/en/roadmap.md) | P0–P3: stack propio, prioridades y lo que no hacemos |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Configuraciones de carrera unificadas y propuestas por configuración |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | FPS de Dynasty y volumen de pistas de evento |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Ruta de circuito compartida y checkpoints fiables |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Checkpoints de circuito desde la salida en parrilla |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Dirección de meta en drag, runoff de rally y selector de circuito |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Dirección de meta en duelo y fix de duelo colgado |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Normalización de grafos de mapa unilaterales para circuito/rally |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Selectores de circuito/rally en mapas de parque, llenado de la biblioteca de pistas |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | División del backend P0, fixes de instalador/Docker, limpieza del grafo |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Chat flotante, trazados con nombre, paleta del HUD, limpieza, capturas nuevas |

## Importante

- No publiques `8080` en internet sin TLS y proxy.
- Tras actualizar el mod de cliente, reinicia `beammp` y pide a los jugadores que se reconecten.
- El Lua de cliente tiene límites de LuaJIT: 200 `local` de nivel superior y 60 upvalues por función. Detalles: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licencia

MIT. El código se puede usar, cambiar y reutilizar en tus proyectos si se conservan el copyright y el texto de la licencia. Texto completo: [LICENSE](LICENSE).
