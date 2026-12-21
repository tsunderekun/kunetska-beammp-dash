[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | **Español** | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

Un panel Flask para un servidor BeamMP y los mods `KunetskaEvents` para carreras, derbi y esferas. El panel muestra estado, energía, logs, chat, mapas, hora y mods. El mod añade trazados, checkpoints, minijuegos y un leaderboard en el HUD.

El panel está pensado para una red local y protegido con inicio de sesión: cuentas Linux por PAM y usuarios locales opcionales con roles. No hace falta publicar el puerto `8080`.

Versión actual: `v1.1.82` — formato anillo con vueltas y HUD de vuelta, ghosting temporal de 5 segundos, autoinicio opcional del calendario, opacidad del HUD y posición de la barra de habilidades, separación operador/admin y panel móvil para estado, carreras y logs. Cambios y actualización: [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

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
| [Panel web](docs/en/dashboard.md) | Estado, energía, logs, chat, mapas, hora, mods, radares |
| [Carreras, derbi y esferas](docs/en/events.md) | Modos, parque de coches, checkpoints, meta, reparación, esferas, minijuegos |
| [Mod de cliente y HUD](docs/en/client-mod.md) | Leaderboard, música, boost, votación, LuaJIT |
| [Comandos en el juego](docs/en/commands.md) | Comandos de chat para carreras, radares y minijuegos |
| [Auditoría UI](docs/en/ui-audit.md) | Comprobación Playwright de maquetación y accesibilidad |
| [Roadmap](docs/en/roadmap.md) | P0–P3: stack propio, prioridades y lo que no hacemos |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Formato anillo, ghosting, autoinicio del calendario, panel móvil |

## Importante

- No publiques `8080` en internet sin TLS y proxy.
- Tras actualizar el mod de cliente, reinicia `beammp` y pide a los jugadores que se reconecten.
- El Lua de cliente tiene límites de LuaJIT: 200 `local` de nivel superior y 60 upvalues por función. Detalles: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licencia

MIT. El código se puede usar, cambiar y reutilizar en tus proyectos si se conservan el copyright y el texto de la licencia. Texto completo: [LICENSE](LICENSE).
