[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | **Português (BR)** | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Versão](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
[![Licença](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Um painel Flask para servidor BeamMP e os mods `KunetskaEvents` para corridas, derby e esferas. O painel mostra status, energia, logs, chat, mapas, hora e mods. O mod adiciona traçados, checkpoints, minijogos e um leaderboard no HUD.

O painel é feito para rede local e protegido por login: contas Linux via PAM e usuários locais opcionais com funções. Não é preciso publicar a porta `8080`.

Versão atual: `v1.8.5` — o modo de escolha de carro `vote` mais uma onda de estabilização (classe de potência e duas linhas de estatísticas no HUD, cartões de escolha legíveis, proteções de eventos do servidor e `car_pick_mode` congelado, fila de comandos e rotação de diário confiáveis, CSP e endurecimento de segurança do painel, interface e capturas atualizadas). Mudanças e atualização: [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

Esta é uma tradução da comunidade. A documentação em inglês é a canônica.

![Status do servidor](docs/screenshots/status.png)

## Início rápido

Se o BeamMP Server já está instalado:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalação do zero, PAM, variáveis de ambiente e atualização: [docs/en/installation.md](docs/en/installation.md).

Depois da instalação o painel abre em `http://<ip-do-servidor>:8080`. Contas do sistema entram via PAM. Um admin também pode criar usuários locais com funções: Sistema → Acesso → Usuários.

## Documentação

| Seção | Conteúdo |
|---|---|
| [Instalação](docs/en/installation.md) | Requisitos, instalação, PAM, variáveis de ambiente, atualização |
| [Docker](docs/en/docker.md) | BeamMP e o painel em um contêiner |
| [Painel web](docs/en/dashboard.md) | Status, energia, logs, chat, mapas, hora, mods, telemetria |
| [Corridas, derby e esferas](docs/en/events.md) | Modos, frota, checkpoints, chegada, reparo, esferas, minijogos |
| [Mod de cliente e HUD](docs/en/client-mod.md) | Leaderboard, música, boost, votação, LuaJIT |
| [Comandos no jogo](docs/en/commands.md) | Comandos de chat para corridas e minijogos |
| [Auditoria de UI](docs/en/ui-audit.md) | Verificação Playwright de layout e acessibilidade |
| [Roadmap](docs/en/roadmap.md) | P0–P3: stack próprio, prioridades e o que não fazemos |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Configurações de corrida unificadas e propostas por configuração |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | FPS de Dynasty e volume das faixas de evento |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Rota de circuito compartilhada e checkpoints confiáveis |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Checkpoints de circuito desde a largada no grid |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Direção da chegada em drag, escape de rally e seletor de circuito |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Direção da chegada em duelo e correção de duelo travado |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Normalização de grafos de mapa unilaterais para circuito/rally |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Seletores de circuito/rally em mapas de parque, preenchimento da biblioteca de pistas |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | Divisão do backend P0, correções de instalador/Docker, limpeza do grafo |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Chat flutuante, traçados nomeados, paleta do HUD, limpeza, capturas novas |

## Importante

- Não publique `8080` na internet sem TLS e proxy.
- Depois de atualizar o mod de cliente, reinicie `beammp` e peça aos jogadores para reconectar.
- O Lua de cliente tem limites do LuaJIT: 200 `local` de nível superior e 60 upvalues por função. Detalhes: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licença

MIT. O código pode ser usado, alterado e reutilizado em seus projetos se o copyright e o texto da licença forem mantidos. Texto completo: [LICENSE](LICENSE).
