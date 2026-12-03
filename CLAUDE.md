# CLAUDE.md

Docker Compose media server stack. 14 containers na stack principal (`media_net`, `nextcloud_net`); observabilidade (`--profile observability`), `postgres_lab` (`manual`) e `cloudflared` (`cloudflare`) são profiles opcionais. Projetos em `projects/` (kazari, mockingbird, timetracker) têm compose próprio. Bot Telegram (Marvin), Tailscale e `cloudflared` (systemd do sistema) rodam no **host**.

## Comandos rápidos

```bash
docker compose up -d              # sobe tudo
docker compose up -d <svc>        # sobe serviço específico
docker compose logs -f <svc>      # logs ao vivo
docker compose restart <svc>      # reinicia
docker compose down               # para tudo
bash setup.sh                     # provisioning inicial
./update-local-ip.sh              # confere e atualiza trusted domains/DNS LAN
./backup.sh                       # backup manual (bancos, configs, .env, projetos)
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
| Homarr | 7575 | home.lab |
| Nextcloud | 8181 / 443 | nextcloud.lab |
| Pi-hole | 53 / 8053 | pihole.lab |
| Portainer | 9000 | — |
| nginx-proxy | 80 / 443 | — |

## .env — variáveis-chave

`PUID`/`PGID`, `TZ=America/Sao_Paulo`, `LOCAL_IP` (domínio confiável adicional do Nextcloud), `TAILSCALE_IP=100.64.0.10`.
Segredos: `PIHOLE_PASSWORD`, `MYSQL_*`, `NEXTCLOUD_ADMIN_*`, `CLOUDFLARE_TUNNEL_TOKEN`.
Bot: `TELEGRAM_TOKEN`, um `TELEGRAM_USER_ID`, `WHISPER_MODEL`.
APIs opcionais: `JELLYFIN_API_KEY`, `BAZARR_API_KEY`.

## Segredos & git

`.env`, `config/`, `media/`, `downloads/` — todos no `.gitignore`. `docker-compose.yml` usa apenas `${VAR}`, nunca valores literais.

## API keys dos serviços

Auto-geradas na primeira boot em `config/<svc>/config.xml` (`<ApiKey>`) ou `config/bazarr/config/config.yaml` (`apikey`).

```bash
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"
```

## Segurança de rede

As portas publicadas pelo Compose usam interfaces IPv4 genéricas e não são publicadas em IPv6. Um timer de usuário detecta a mudança de rota e atualiza `LOCAL_IP`, os trusted domains do Nextcloud e o DNS LAN do Mockingbird, reiniciando apenas Nextcloud e Pi-hole quando necessário. O firewall do host/roteador continua sendo o controle de acesso entre redes.

## Backup e timers do host

Timers systemd de usuário (`~/.config/systemd/user/`, linger ativo):

- `homelab-backup.timer` — 04:00 diário, roda `backup.sh` → `~/backups/homelab/<data>/` (7 dias). Inclui dump do MariaDB do Nextcloud, `pg_dumpall` do Mockingbird, `config/` (sem metadados do Jellyfin, listas do Pi-hole e código do Nextcloud), `.env`, `bot/`, `observability/` e `projects/*/{.env,data}`. **Não inclui** `media/`, `downloads/` nem `nextcloud_data/` (~46 GB). Fica no mesmo disco: copiar para disco externo/nuvem para proteger contra falha do disco.
- `nextcloud-cron.timer` — a cada 5 min, `cron.php` (modo `cron` do Nextcloud; janela de manutenção às 03:00 BRT).
- `media-local-ip.timer` — a cada 30 s, `update-local-ip.sh --apply`.

## Nextcloud

Imagem fixada em versão principal (`nextcloud:35`). O Nextcloud só atualiza **uma versão principal por vez**: para subir, trocar para `36`, `docker compose pull nextcloud && docker compose up -d nextcloud`, conferir `occ status`. Nunca voltar para `latest`. Rodar `./backup.sh` antes.

## Hardware transcoding (Jellyfin)

Intel VAAPI/QSV via `/dev/dri`, GIDs `44` (video) e `992` (render). **HEVC encode não suportado**; H264 só em modo CQP (`-qp 26` alta qualidade, `-qp 28` menor). `encode_light.sh` cria versão leve de filmes pesados.

## DNS `.lab` + nginx-proxy

Pi-hole resolve `*.lab` → `100.64.0.10` (Tailscale) via `config/pihole/etc-dnsmasq.d/02-lab.conf`. nginx-proxy roteia por `Host` header para os containers. Para adicionar serviço: novo bloco `server` em `config/nginx-proxy/conf.d/default.conf` + `docker compose restart nginx-proxy`.

**Gotchas:** qBittorrent exige `Host qbittorrent:8080` (não `$host`) — senão 401/CSRF. Homarr precisa de `HOSTNAME=0.0.0.0` no compose.

Sem Tailscale na LAN: usar IP direto (ex: `http://192.168.0.12:8096`).

FlareSolverr não publica porta: só o Prowlarr o usa, via `http://flaresolverr:8191` (indexers com tag `1`).

## Tailscale

Host: nó `homelab`, IP `100.64.0.10`. Subnet router `192.168.0.0/24`. SSH habilitado. Ethernet `enp3s0f0` (métrica 100, preferida) e Wi-Fi `wlp2s0` (métrica 600, failover); as portas principais não dependem dos IPs DHCP dessas interfaces.

## Bot Telegram (Marvin)

Roda como **systemd user service no host** (`~/.config/systemd/user/telegram-bot.service`), não no Docker. Todo o código em `bot/bot.py`.

```bash
journalctl --user -u telegram-bot -f   # logs (ver depois de qualquer restart)
systemctl --user restart telegram-bot  # aplicar mudanças
systemctl --user status telegram-bot
```

**Atenção:** erro de sintaxe causa crash-loop a cada 10s. Sempre conferir logs após restart.

### Acesso e modelo

O bot aceita exatamente um `TELEGRAM_USER_ID`; configuração vazia, inválida ou múltipla fecha o acesso. Usuários não autorizados só podem consultar o próprio `/id`.

Mensagens usam Codex GPT-6 Luna em sessão efêmera, sandbox somente leitura, raciocínio baixo, timeout de três minutos e intervalo de 15 segundos. Comandos administrativos predefinidos exigem o ID autorizado.

### Config `.env` vs unit systemd

Unit fixa `WORKSPACE` e `LD_LIBRARY_PATH`; demais opções vivem no `.env`. O Codex CLI é encontrado em `~/.local/bin/codex` e usa a autenticação do usuário.

### Editar o bot

1. Editar `bot/bot.py`
2. `systemctl --user restart telegram-bot` ou `/reboot` pelo Telegram
3. Conferir logs — edição ruim causa crash-loop

O bot não inicia subprocessos de Claude; somente o ID administrador configurado pode usar o assistente.
