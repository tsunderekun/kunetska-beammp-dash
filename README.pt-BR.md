[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | **Português (BR)** | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

Um painel Flask para servidor BeamMP e os mods `KunetskaEvents` para corridas, derby e esferas. O painel mostra status, energia, logs, chat, mapas, hora e mods. O mod adiciona traçados, checkpoints, minijogos e um leaderboard no HUD.

O painel é feito para rede local e protegido por login: contas Linux via PAM e usuários locais opcionais com funções. Não é preciso publicar a porta `8080`.

Versão atual: `v1.1.82` — formato anel com voltas e HUD de volta, ghosting temporário de 5 segundos, auto-start opcional do calendário, opacidade do HUD e posição da barra de habilidades, separação operador/admin e painel móvel para status, corridas e logs. Mudanças e atualização: [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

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
| [Painel web](docs/en/dashboard.md) | Status, energia, logs, chat, mapas, hora, mods, radares |
| [Corridas, derby e esferas](docs/en/events.md) | Modos, frota, checkpoints, chegada, reparo, esferas, minijogos |
| [Mod de cliente e HUD](docs/en/client-mod.md) | Leaderboard, música, boost, votação, LuaJIT |
| [Comandos no jogo](docs/en/commands.md) | Comandos de chat para corridas, radares e minijogos |
| [Auditoria de UI](docs/en/ui-audit.md) | Verificação Playwright de layout e acessibilidade |
| [Roadmap](docs/en/roadmap.md) | P0–P3: stack próprio, prioridades e o que não fazemos |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Formato anel, ghosting, auto-start do calendário, painel móvel |

## Importante

- Não publique `8080` na internet sem TLS e proxy.
- Depois de atualizar o mod de cliente, reinicie `beammp` e peça aos jogadores para reconectar.
- O Lua de cliente tem limites do LuaJIT: 200 `local` de nível superior e 60 upvalues por função. Detalhes: [docs/en/client-mod.md](docs/en/client-mod.md).

## Licença

MIT. O código pode ser usado, alterado e reutilizado em seus projetos se o copyright e o texto da licença forem mantidos. Texto completo: [LICENSE](LICENSE).
