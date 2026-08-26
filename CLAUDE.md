# CLAUDE.md

Docker Compose media server stack. 15 containers em duas redes (`media_net`, `nextcloud_net`). Bot Telegram (Marvin) e Tailscale rodam no **host** (fora do Docker).

## Comandos rápidos

```bash
docker compose up -d              # sobe tudo
docker compose up -d <svc>        # sobe serviço específico
docker compose logs -f <svc>      # logs ao vivo
docker compose restart <svc>      # reinicia
docker compose down               # para tudo
bash setup.sh                     # provisioning inicial
./update-local-ip.sh              # detecta IP LAN e reconfigura containers
```

## Serviços e portas

| Serviço | Porta | `.lab` |
|---|---|---|
| Prowlarr | 9696 | prowlarr.lab |
| Radarr | 7878 | radarr.lab |
| Sonarr | 8989 | sonarr.lab |
| Lidarr | 8686 | lidarr.lab |
| Bazarr | 6767 | bazarr.lab |
| qBittorrent | 8080 | qbit.lab |
| Jellyfin | 8096 | jellyfin.lab |
| Plex | 32400 | plex.lab |
| Homarr | 7575 | home.lab |
| Nextcloud | 8181 / 443 | nextcloud.lab |
| Pi-hole | 53 / 8053 | pihole.lab |
| Portainer | 9000 | — |
| Ollama | 11434 | — |
| nginx-proxy | 80 / 443 | — |

## .env — variáveis-chave

`PUID`/`PGID`, `TZ=America/Sao_Paulo`, `LOCAL_IP` (auto), `TAILSCALE_IP=100.64.0.10`.
Segredos: `PIHOLE_PASSWORD`, `MYSQL_*`, `NEXTCLOUD_ADMIN_*`, `CLOUDFLARE_TUNNEL_TOKEN`.
Bot: `TELEGRAM_TOKEN`, `TELEGRAM_USER_ID`, `TELEGRAM_GUEST_IDS`, `OLLAMA_MODEL`, `GUEST_MODEL`, `WHISPER_MODEL`, `CLAUDE_ENABLED`, `OLLAMA_THINK`.
APIs opcionais: `JELLYFIN_API_KEY`, `PLEX_TOKEN`, `BAZARR_API_KEY`.

## Segredos & git

`.env`, `config/`, `media/`, `downloads/`, `.claude_bot_sessions.json`, `.ollama_history.json` — todos no `.gitignore`. `docker-compose.yml` usa apenas `${VAR}`, nunca valores literais.

## API keys dos serviços

Auto-geradas na primeira boot em `config/<svc>/config.xml` (`<ApiKey>`) ou `config/bazarr/config/config.yaml` (`apikey`).

```bash
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"
```

## Segurança de rede

Jellyfin, Nextcloud e nginx-proxy vinculam portas **apenas** em `${LOCAL_IP}` e `${TAILSCALE_IP}` (não em `0.0.0.0`). Se o IP LAN mudar: `./update-local-ip.sh`. Automatizado via systemd (`media-local-ip.service`) e NetworkManager dispatcher.

## Hardware transcoding (Jellyfin)

Intel VAAPI/QSV via `/dev/dri`, GIDs `44` (video) e `992` (render). **HEVC encode não suportado**; H264 só em modo CQP (`-qp 26` alta qualidade, `-qp 28` menor). `encode_light.sh` cria versão leve de filmes pesados.

## DNS `.lab` + nginx-proxy

Pi-hole resolve `*.lab` → `100.64.0.10` (Tailscale) via `config/pihole/etc-dnsmasq.d/02-lab.conf`. nginx-proxy roteia por `Host` header para os containers. Para adicionar serviço: novo bloco `server` em `config/nginx-proxy/conf.d/default.conf` + `docker compose restart nginx-proxy`.

**Gotchas:** qBittorrent exige `Host qbittorrent:8080` (não `$host`) — senão 401/CSRF. Homarr precisa de `HOSTNAME=0.0.0.0` no compose.

Sem Tailscale na LAN: usar IP direto (ex: `http://192.168.0.11:8096`).

## Tailscale

Host: nó `homelab`, IP `100.64.0.10`. Subnet router `192.168.0.0/24`. SSH habilitado. Ethernet `enp2s0` (`192.168.0.11`) / WiFi `wlp3s0` (`192.168.0.14`) — `update-local-ip.sh` detecta qual está ativo.

## Bot Telegram (Marvin)

Roda como **systemd user service no host** (`~/.config/systemd/user/telegram-bot.service`), não no Docker. Todo o código em `bot/bot.py`.

```bash
journalctl --user -u telegram-bot -f   # logs (ver depois de qualquer restart)
systemctl --user restart telegram-bot  # aplicar mudanças
systemctl --user status telegram-bot
```

**Atenção:** erro de sintaxe causa crash-loop a cada 10s. Sempre conferir logs após restart.

### Auth do Claude CLI

O OAuth do CLI expira e, quando o refresh falha, ele **zera** os tokens em
`~/.claude/.credentials.json` (`accessToken`/`refreshToken` viram `""`). O bot detecta isso em
três pontos: no boot, num job a cada 30 min e em cada chamada ao CLI (`error:
"authentication_failed"` no stream, `is_error` + texto no `result`). Avisa o master no Telegram
(1 aviso a cada 24 horas) e o estado aparece em `/info`.

Renovar exige login interativo no host, como `homelab`: `claude` → `/login`. Não precisa reiniciar
o bot — o CLI é um subprocesso novo a cada chamada.

### Tiers de acesso

- **Master** (`TELEGRAM_USER_ID`): tudo, Claude com `--dangerously-skip-permissions`
- **Guest** (`TELEGRAM_GUEST_IDS`): apenas Claude Sonnet, sem acesso a filesystem/shell
- **Desconhecido**: só `/id`

### Roteamento (route_and_reply)

1. Mensagem contém "claude" → força Claude CLI (master; guest respeita `CLAUDE_ENABLED`)
2. Modelo local classifica TASK vs CHAT → TASK vai ao Claude, CHAT responde localmente
3. Resposta local dispara `_cannot_answer` → escala para Claude
4. Erro no router → Claude por padrão
5. `CLAUDE_ENABLED=false` → só master com "claude" usa Claude; demais ficam no Ollama

Emojis: 👾 = Claude, ⚡️ = Ollama.

### Config `.env` vs unit systemd

Unit fixa apenas `OLLAMA_URL`, `WORKSPACE`, `LD_LIBRARY_PATH`. Tudo mais vive no `.env`. `OLLAMA_MODEL` no `.env` é a fonte de verdade (editar + restart muda o modelo).

### Editar o bot

1. Editar `bot/bot.py`
2. `systemctl --user restart telegram-bot` ou `/reboot` pelo Telegram
3. Conferir logs — edição ruim causa crash-loop

`bot/CLAUDE.md` (não este arquivo) é carregado pelo subprocesso Claude CLI do bot.
