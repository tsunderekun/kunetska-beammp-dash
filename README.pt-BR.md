[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | **Português (BR)** | [Français](README.fr.md) | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Versão](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![Licença](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)

Um painel web auto-hospedado e uma suíte de mods de eventos de corrida para servidores BeamMP no BeamNG.drive: status e energia do servidor, logs e chat, mapas e hora do dia, configurações de corrida e calendário, biblioteca de pistas, RBAC e notificações, além dos mods de servidor e cliente `KunetskaEvents` para corridas, derby, esferas e duelos.

O painel é feito para rede local e protegido por login: contas Linux via PAM e usuários locais opcionais do painel com funções. Não publique a porta `8080` na internet sem TLS e proxy reverso.

## Recursos

- **Painel web:** status e energia, logs e console, chat, mapas e hora, histórico, temporadas, análise e telemetria, módulos e mods, moderação, backups, notificações, Prometheus `/metrics`, funções e acesso. Dez temas com BeamNG Classic por padrão, logotipo próprio e layout móvel.
- **Mod de servidor:** formatos `sprint`, `rally`, `ring`, `drag`, `derby` e `heat_final`, configurações de corrida unificadas e calendário, propostas de corrida por configuração, validação de trajeto antes da contagem, checkpoints, ready-check, ghosting, reparo e DNF, esferas e habilidades por classe, duelos, avaliação de pistas, cache de pistas e sincronização de horário.
- **Escolha de carro e HUD:** `car_pick_mode` com `random`, `player` e `vote`, seletor de carro no HUD com configuração fixa, prévias, classe de potência e duas linhas de estatísticas, votação ao vivo com desempate, leaderboard, seletores de resultados e pistas, música, boost, recuperação, habilidades e marcadores.
- **Missões solo:** a tela «Trabalho» do HUD inicia corridas de táxi e entrega em um mercado compartilhado (até três ofertas chegando aos poucos, aceitas pelo id do pedido), com biblioteca de rotas ligada ao mapa, ajustes de Trabalho no painel (classes de veículo, tempos limite, substituições de classes de mods), tarifas por potência, avaliação de 5 estrelas, manequim de passageiro, rádio local do motorista e rota GPS com marcador de destino. A aba «Trabalho» do painel mostra o resumo, as últimas missões e os melhores motoristas; o único interruptor é o módulo `missions` na aba «Módulos e plugins».
- **Música opcional:** a música de corrida é um módulo opcional do painel (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Com `KUNETSKA_AUDIO=0` ou sem `audio_module.py`, o restante do painel continua funcionando e `/api/audio/*` retorna 404.

## Início rápido

Se o BeamMP Server já estiver instalado no Linux (os instaladores Debian/Ubuntu usam `apt-get`, `systemd` e `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Instalação do zero, PAM, variáveis de ambiente e atualização: [docs/en/installation.md](docs/en/installation.md). Docker: [docs/en/docker.md](docs/en/docker.md).

Após a instalação, o painel abre em `http://<server-ip>:8080`. Contas Linux entram via PAM; um administrador pode criar usuários locais do painel com funções.

## Documentação

- [Índice da documentação](docs/README.md) — guias de usuário, notas de desenvolvimento, arquitetura e contratos.
- [Instalação](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Painel web](docs/en/dashboard.md)
- [Corridas, derby e esferas](docs/en/events.md) · [Mod de cliente e HUD](docs/en/client-mod.md) · [Comandos no jogo](docs/en/commands.md)
- [Notificações](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [Auditoria de UI](docs/en/ui-audit.md) · [Smoke test no jogo](docs/en/game-smoke.md)
- [Notas da versão v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

A documentação em inglês é a canônica; arquitetura e contratos estão apenas em russo. Esta é uma tradução comunitária resumida.

## Contribuição e segurança

Contribuições são bem-vindas: veja [CONTRIBUTING.md](CONTRIBUTING.md). Relate vulnerabilidades em particular conforme [SECURITY.md](SECURITY.md). O histórico completo está em [CHANGELOG.md](CHANGELOG.md).

## Licença

MIT, veja [LICENSE](LICENSE).
