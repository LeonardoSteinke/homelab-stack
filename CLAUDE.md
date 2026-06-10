# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

A Docker Compose media server stack with automated download, organization, subtitle fetching, and streaming. All services run as containers managed by `docker-compose.yml`.

## Common commands

```bash
# Start the full stack
docker compose up -d

# Start a single service
docker compose up -d radarr

# View live logs for a service
docker compose logs -f radarr

# Restart a service
docker compose restart bazarr

# Stop everything
docker compose down

# Re-run provisioning after a fresh stack boot
bash setup.sh
```

## Stack services and ports

Full stack is 15 containers across two Docker networks (`media_net`,
`nextcloud_net`). Direct host ports below; most are also reachable by name via the
reverse proxy (see "Local domain names").

| Service | Role | Port | `.lab` name |
|---|---|---|---|
| Prowlarr | Indexer manager | 9696 | prowlarr.lab |
| Radarr | Movie automation | 7878 | radarr.lab |
| Sonarr | TV series automation | 8989 | sonarr.lab |
| Lidarr | Music automation | 8686 | lidarr.lab |
| Bazarr | Subtitle downloader (pt-BR) | 6767 | bazarr.lab |
| qBittorrent | Torrent client | 8080 | qbit.lab |
| Jellyfin | Media server | 8096 | jellyfin.lab |
| Plex | Alternate media server | 32400 | plex.lab |
| Homarr | Dashboard | 7575 | home.lab |
| Nextcloud | Self-hosted drive | 8181 (HTTP), 443 via proxy | nextcloud.lab (HTTPS) |
| Pi-hole | DNS + ad-block, `.lab` resolver | 53, 8053 (admin) | pihole.lab |
| Portainer | Docker management UI | 9000 | — |
| Ollama | Local LLM (bot router/chat) | 11434 | — |
| nginx-proxy | Reverse proxy (`.lab` routing) | 80, 443 | — |
| cloudflared | Cloudflare Tunnel (optional) | — | — |

Plus `nextcloud_db` (MariaDB, internal only). Infra layered on top, **not** in
compose: the **Telegram bot (Marvin)** and **Tailscale** both run on the host —
see their sections below.

## Directory layout

```
Media_Server/
├── docker-compose.yml
├── setup.sh                     # one-shot setup + provisioning script
├── update-local-ip.sh           # detecta IP LAN ativo e reconfigura containers
├── encode_light.sh              # cria versão leve de filmes pesados (VAAPI H264)
├── .env                         # secrets (git-ignored); see .env.example
├── .env.example                 # template, placeholders only (tracked)
├── .gitignore
├── bot/                         # Telegram bot "Marvin" (host service)
│   ├── bot.py                   # lógica completa do bot
│   ├── tests.py                 # 46 testes unitários (sem dependências externas)
│   ├── CLAUDE.md · requirements.txt · install-host.sh · venv/
├── config/<service>/            # persistent per-container config (git-ignored)
│   ├── nginx-proxy/conf.d/      # reverse-proxy routes (.lab)
│   └── pihole/etc-dnsmasq.d/    # 02-lab.conf — *.lab wildcard DNS
├── media/                       # git-ignored (tens de GB)
│   ├── filmes/   → /movies   (Radarr, Bazarr, Jellyfin, Plex)
│   ├── series/   → /tv       (Sonarr, Bazarr)
│   └── musicas/  → /music    (Lidarr)
└── downloads/                   # shared download dir for the *arr apps (git-ignored)
```

> Plex does **not** store config under `./config`; it uses the named Docker volume `media_server_plex_config`.

## Environment variables (`.env`)

`.env` is git-ignored; the full annotated template is **`.env.example`** (tracked,
placeholders only) — `cp .env.example .env` and fill in. `setup.sh` generates the
file and random passwords if absent. Key variables:

- `PUID` / `PGID` — run containers as the host user (avoid permission issues)
- `TZ` — `America/Sao_Paulo`
- `PLEX_CLAIM` — optional token from https://www.plex.tv/claim (valid 4 min)
- `PIHOLE_PASSWORD`, `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`,
  `NEXTCLOUD_ADMIN_USER` / `NEXTCLOUD_ADMIN_PASSWORD` — service credentials
- `CLOUDFLARE_TUNNEL_TOKEN` — optional, for the Cloudflare Tunnel
- `LOCAL_IP` — IP LAN ativo (atualizado automaticamente por `update-local-ip.sh`)
- `TAILSCALE_IP` — IP fixo da interface Tailscale (`100.64.0.10`)
- Bot (Marvin): `TELEGRAM_TOKEN`, `TELEGRAM_USER_ID` (master), `TELEGRAM_GUEST_IDS`,
  `OLLAMA_MODEL`, `GUEST_MODEL`, `WHISPER_MODEL` — see the Telegram bot section

## How `setup.sh` works

1. Generates `.env` if missing.
2. Creates `config/`, `media/`, and `downloads/` directories.
3. Runs `docker compose up -d`.
4. Waits for Radarr and Sonarr to write their `config.xml`, reads the auto-generated API key via Python 3, then calls their REST APIs to:
   - Cap quality sizes at **85 MB/min** (~10 GB for a 120-min film).
   - Add `/movies` as Radarr's root folder and import a Letterboxd watchlist.

## API key locations

API keys are auto-generated and written to XML by each service on first boot:
- Radarr: `./config/radarr/config.xml` → `<ApiKey>`
- Sonarr: `./config/sonarr/config.xml` → `<ApiKey>`
- Bazarr: `./config/bazarr/config/config.yaml` → `apikey`

To read a key from shell:
```bash
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"
```

## Automation flow

1. qBittorrent downloads torrent → `/downloads` (category `radarr` or `sonarr`)
2. Radarr/Sonarr detects completed download → imports to `/media/filmes/` or `/media/series/`
3. Radarr auto-deletes source files after import (configurable via Settings → Download Clients → Completed Download Handling)
4. Jellyfin/Plex scan libraries and expose the file
5. Bazarr detects new media and fetches pt-BR subtitles automatically

## Download quality policy (Radarr / Sonarr)

Goal: only proper 720p/1080p, **never cinema-cam junk** (CAM, TS/TELESYNC,
TC/TELECINE, SCR/DVDSCR, R5, WORKPRINT).

- **Quality profile** for all movies + the Letterboxd import list is
  **#6 "HD - 720p/1080p"** (allows HDTV/Bluray 720p+1080p and Remux-1080p only).
  The cam-grade *qualities* simply aren't in the allowed list, so Radarr won't
  grab them. Profiles `Any`/`SD` still contain those qualities — don't use them.
- **Custom format `Cam/Bootleg`** (id 1 in both Radarr and Sonarr) matches cam/
  bootleg keywords in the release title and is scored **-10000** in every profile
  (with `minFormatScore = 0`), so a mislabeled cam is rejected as a safety net.
  The `CAM` sub-pattern uses a year-context lookbehind so it won't false-positive
  on the legit movie *Cam (2018)*.
- Not using 4K by default (storage/bandwidth + the 85 MB/min size cap). To enable:
  switch movies/import list to a profile that allows 2160p (or build an
  "HD+UHD no-cam" profile) — the `Cam/Bootleg` format already applies there too.

Manage via the Radarr/Sonarr API (keys in `config/<svc>/config.xml`); endpoints
`/api/v3/qualityprofile`, `/customformat`, `/movie/editor`, `/importlist`.

## Segurança de rede — port binding

Jellyfin, Nextcloud e nginx-proxy têm as portas vinculadas **apenas** a duas interfaces:
- `${LOCAL_IP}` — IP LAN ativo (ethernet ou WiFi, gerenciado por `update-local-ip.sh`)
- `${TAILSCALE_IP}` — interface Tailscale (`100.64.0.10`)

Nenhum desses serviços escuta em `0.0.0.0`. Os demais serviços (*arr, qBit, etc.) ficam
em `0.0.0.0` mas só são acessíveis na LAN (sem port forwarding no roteador).

**Se o IP da LAN mudar** (ex.: plugar/desplugar cabo ethernet):
```bash
./update-local-ip.sh          # detecta e aplica se necessário
./update-local-ip.sh --check  # só verifica
```

O script é automatizado via:
- `~/.config/systemd/user/media-local-ip.service` — roda no boot após a rede subir
- `/etc/NetworkManager/dispatcher.d/99-media-server` — dispara ao plugar/desplugar cabo

Logs: `journalctl --user -u media-local-ip -f`

## Hardware transcoding

Jellyfin é configurado com Intel VAAPI/QSV via `/dev/dri`. O container roda com GIDs
`44` (video) e `992` (render). Se transcoding falhar, verifique se esses GIDs batem com
os grupos do host para `/dev/dri`.

**GPU VAAPI — limitações conhecidas:**
- HEVC encode (`hevc_vaapi`) não suportado nessa GPU
- H264 encode (`h264_vaapi`) suportado apenas em modo CQP (qualidade fixa, sem bitrate-alvo)
- Use `-qp 26` para qualidade alta ou `-qp 28` para arquivos menores

## encode_light.sh — versões leves de filmes

Para filmes pesados (> 4 Mbps) que travam em WiFi, cria uma versão H264 VAAPI leve
que o Jellyfin exibe como versão alternativa do mesmo filme.

```bash
DRY_RUN=1 ./encode_light.sh              # lista candidatos sem encodar
./encode_light.sh                        # processa toda a biblioteca
./encode_light.sh "caminho/filme.mkv"    # arquivo específico
QP=28 ./encode_light.sh                  # qualidade menor / arquivo menor
```

Saída: `<nome> [light].mkv` na mesma pasta do original (~8× tempo real na GPU).
No Jellyfin: Dashboard → Biblioteca → Editar → Avançado → "Mesclar múltiplas versões".

## Manual post-setup steps (not automated)

1. Prowlarr → Settings → Apps → add Radarr and Sonarr
2. Prowlarr → Indexers → add indexers and sync
3. Bazarr → Settings → Radarr/Sonarr → paste API keys
4. Bazarr → Settings → Providers → add opensubtitles.com
5. qBittorrent → Preferences → Web UI → set username/password

## Local domain names (`.lab`) + dashboard

Services are reachable by name without a port, e.g. `http://jellyfin.lab`,
`http://radarr.lab`, and the Homarr dashboard at `http://home.lab`. Access is
**Tailscale-first**: the names point at the host's Tailscale IP, so they work
anywhere with Tailscale on (home or remote) without touching the router. How:

- **Pi-hole** (DNS) resolves a wildcard `*.lab` (incl. `home.lab`) → the host's
  **Tailscale IP `100.64.0.10`** via `config/pihole/etc-dnsmasq.d/02-lab.conf`
  (`address=/lab/100.64.0.10`). Pi-hole v6 ignores `/etc/dnsmasq.d` unless
  `FTLCONF_misc_etc_dnsmasq_d=true`, and only answers LAN-local queries unless
  `FTLCONF_dns_listeningMode=ALL` (both set in the `pihole` compose env — the
  latter lets it answer queries arriving over Tailscale).
- **nginx-proxy** (`config/nginx-proxy/conf.d/default.conf`) listens on :80 and
  routes by `Host` header to each container. It is attached to **both**
  `media_net` and `nextcloud_net` so it can reach every service by container
  name. Uses Docker's resolver (`127.0.0.11`) so a stopped backend doesn't break
  nginx at boot. Unknown names → redirect to `http://home`.

Name → backend map lives entirely in `default.conf`. **To add a service:** copy
a `server { listen 80; server_name X.lab; ... }` block, set `server_name` and the
`set $up http://<container>:<port>;`, then `docker compose restart nginx-proxy`.
No DNS change needed — the `*.lab` wildcard already covers it. The Homarr
dashboard is `home.lab`; unmatched names redirect there.

Gotchas baked into the config:
- **qBittorrent** validates the `Host` header → its block sends
  `Host qbittorrent:8080` (not `$host`), else 401/CSRF.
- **Homarr** is on two networks; its Next.js binds one IP unless
  `HOSTNAME=0.0.0.0` (set in compose), otherwise nginx gets 502.

### Using the names from clients

The model is Tailscale-only (no router/DHCP changes). On any device with Tailscale
running, `.lab` works at home and remotely. One one-time setup in the Tailscale
**admin console** (web, not the router):

- **DNS → split DNS:** add a nameserver `100.64.0.10` restricted to the `lab`
  domain (https://login.tailscale.com/admin/dns). The tailnet then resolves `*.lab`
  via Pi-hole, which returns the host's Tailscale IP. No subnet route needed (the
  names point at the node itself, directly reachable on the tailnet).

On the LAN **without** Tailscale, there are no `.lab` names — use the IP directly,
e.g. `http://192.168.0.11:8096`.

## Remote access (Tailscale)

Remote/VPN access runs on the **host** (systemd `tailscaled`, not Docker).

- **Node:** `homelab` · Tailscale IP **100.64.0.10** · MagicDNS
  `homelab.tail0000.ts.net`. With Tailscale on, every service is reachable
  remotely (the `.lab` names, or `100.64.0.10:<port>`).
- **Subnet router:** advertises `192.168.0.0/24` (`tailscale up --advertise-routes`),
  so other LAN devices are reachable too. Needs one-time approval in the admin
  console (Machines → `homelab` → Edit route settings). Not required for the `.lab`
  names (those target the node directly). IP forwarding is persisted in
  `/etc/sysctl.d/99-tailscale.conf`.
- **Tailscale SSH:** enabled (`tailscale ssh homelab`).
- **Perf:** UDP GRO tuning on `enp2s0`, reapplied at boot by the
  `tailscale-udp-gro.service` systemd unit (recommended for subnet routers).

Common ops: `tailscale status`, `sudo tailscale up --advertise-routes=192.168.0.0/24 --ssh`,
rename with `sudo tailscale set --hostname=<name>`.

O host alterna entre **ethernet** `enp2s0` (`192.168.0.11`) e **WiFi** `wlp3s0`
(`192.168.0.14`). O `update-local-ip.sh` detecta qual está ativo e atualiza `LOCAL_IP`
no `.env` automaticamente. Verificar com `ip addr show` se houver dúvida.

## Credentials

All passwords live in `.env` (git-ignored) — never hard-code them here or in any
tracked file.

- Most web UIs: user `admin`, password = the value set in `.env`
  (`PIHOLE_PASSWORD` / `NEXTCLOUD_ADMIN_PASSWORD` / etc.).
- qBittorrent: check `docker logs qbittorrent` for the one-time temp password on
  first boot, then change it.
- Service API keys (Radarr/Sonarr/Bazarr/etc.) are auto-generated under `config/`
  (also git-ignored). Read them with the snippet in "API key locations".

## Secrets & git hygiene

This repo is meant to be versioned **without secrets**. `.gitignore` excludes
`.env`, the entire `config/` tree (API keys, DB data, TLS keys, tokens),
`media/`, `downloads/`, and the bot's runtime state
(`.claude_bot_sessions.json`, `.ollama_history.json` — contain user IDs and chat
history). What IS tracked: `docker-compose.yml`, `setup.sh`, `bot/` source,
`CLAUDE.md`, and `.env.example` (placeholders only). Before committing, confirm no
real password/token/API-key/user-ID landed in a tracked file. `docker-compose.yml`
must reference secrets via `${VAR}` only.

## Telegram bot (Marvin)

A personal homelab assistant on Telegram, named **Marvin**. It routes messages
between a fast local model (Ollama) and the Claude Code CLI, transcribes voice
notes (Whisper), and exposes maintenance commands. It runs as a **systemd *user*
service on the host** (NOT inside Docker — the `bot/Dockerfile` exists but is not
the active deployment).

**Personality:** Marvin has a fixed persona (the paranoid android from
*Hitchhiker's Guide* — brilliant, dry, pessimistic, lightly sarcastic but always
helpful), defined in `MARVIN_IDENTITY` and injected as the system prompt on
**both** paths (Claude via `--append-system-prompt`, Ollama via the `system`
message). Edit that one constant to change the tone everywhere.

### Files

```
bot/
├── bot.py            # entire bot — single file, all logic
├── CLAUDE.md         # minimal homelab context loaded by the Claude CLI subprocess
├── requirements.txt  # python-telegram-bot, httpx, faster-whisper, requests
├── install-host.sh   # installer: Node 20, ffmpeg, Claude CLI, venv, systemd unit
├── Dockerfile        # unused alternative (host deploy is the real one)
└── venv/             # python virtualenv the service runs from
```

Runtime state lives in the **project root** (not in `bot/`), all auto-managed:
- `.env` — secrets + config (also the `EnvironmentFile` for the service)
- `.claude_bot_sessions.json` — `{uid: claude_session_id}`, per-user context
- `.ollama_history.json` — `{uid: [messages]}`, per-user local-model memory

The systemd unit lives at `~/.config/systemd/user/telegram-bot.service`.

### Service management

```bash
journalctl --user -u telegram-bot -f      # live logs (routing decisions logged here)
systemctl --user restart telegram-bot     # apply code changes
systemctl --user status telegram-bot      # health
systemctl --user stop telegram-bot        # stop
```

`Restart=on-failure` / `RestartSec=10`: if `bot.py` has a syntax/import error the
service crash-loops every 10s. **Always check the logs after a restart.** Linger
is enabled (`loginctl enable-linger`) so it survives logout/boot.

### Configuration — `.env` vs the unit

The service loads `.env` via `EnvironmentFile`, then the unit's inline
`Environment=` lines override it. The unit pins only **infrastructure** values
that aren't user-tunable: `OLLAMA_URL`, `WORKSPACE`, and `LD_LIBRARY_PATH` (CUDA
libs for Whisper GPU). Everything tunable lives in `.env` — **`.env` is the
single source of truth for `OLLAMA_MODEL`** (no longer pinned in the unit), so
editing it + restart changes the model. `/model` also switches it at runtime.

| Variable | Where | Purpose |
|---|---|---|
| `TELEGRAM_TOKEN` | `.env` | Bot token from BotFather |
| `TELEGRAM_USER_ID` | `.env` | Master ID(s), comma-separated — full access |
| `TELEGRAM_GUEST_IDS` | `.env` | Guest IDs, comma-separated — limited access |
| `OLLAMA_MODEL` | `.env` | Local chat model, e.g. `qwen3:1.7b` |
| `GUEST_MODEL` | `.env` | Claude model for guests (`haiku`/`sonnet`); switchable via `/model` |
| `WHISPER_MODEL` | `.env` | Whisper size (`small`, etc.) |
| `CLAUDE_ENABLED` | `.env` | `true`/`false` — enable/disable Claude globally; master can always force with "claude" in message |
| `OLLAMA_THINK` | `.env` | `true`/`false` — enable qwen3 thinking mode in chat (default `false`; adds ~5–15 s latency) |
| `JELLYFIN_API_KEY` | `.env` | Jellyfin API key for `/scan` (create at jellyfin.lab → Dashboard → API Keys) |
| `PLEX_TOKEN` | `.env` | Plex token for `/scan`; optional — auto-read from container via `docker exec` if unset |
| `BAZARR_API_KEY` | `.env` | Bazarr API key for `/legendas`; optional — auto-read from `config/bazarr/config/config.yaml` |
| `OLLAMA_URL` | unit | Ollama endpoint (`http://localhost:11434`) |
| `WORKSPACE` | unit | project root; Claude CLI subprocess runs from `$WORKSPACE/bot/` (loads `bot/CLAUDE.md`, not the root one) |

### External dependencies (must be present on the host)

- **`claude` CLI** (npm global `@anthropic-ai/claude-code`) — the Claude path
- **Ollama** at `localhost:11434` — local model + the router; missing → `/model`
  fails and chat falls back to Claude
- **ffmpeg** — Whisper audio decoding
- **NVIDIA CUDA libs** (in the venv via `install-host.sh`) — Whisper on GPU, with
  automatic fallback float16 → int8_float16 → int8 → CPU

### Access tiers (fail-closed)

- **Master** (`TELEGRAM_USER_ID`): every command; Claude Code with
  `--dangerously-skip-permissions` (full tools)
- **Guest** (`TELEGRAM_GUEST_IDS`): Claude **Sonnet** only, `WebSearch`/`WebFetch`
  allowed, `Bash/Read/Write/Edit/NotebookEdit/Task` denied — no filesystem/shell,
  can't read secrets. Every guest message is forwarded to the master's chat.
- **Unknown**: only `/id` works (to discover their ID and request access).

Decorators enforce this: `@auth` (master+guest), `@master_only` (master),
`/id` intentionally has neither.

### Commands

| Command | Tier | Action |
|---|---|---|
| `/status` | master | Docker container status (via Claude) |
| `/logs <svc>` | master | last 30 log lines + diagnosis (via Claude) |
| `/restart <svc>` | master | `docker compose restart <svc>` (via Claude) |
| `/links` | master | list all service URLs (local IP, Tailscale IP, `.lab`) — no Claude, instant |
| `/scan` | master | trigger library refresh on Jellyfin + Plex via their APIs — no Claude |
| `/legendas` | master | trigger Bazarr `search_wanted_movies` + `search_wanted_series` tasks — no Claude |
| `/model [haiku\|sonnet\|opus]` | master | show / switch the **guest** Claude model; persisted to `.env` as `GUEST_MODEL`. Master always uses the CLI default (no `--model`). |
| `/claude [on\|off]` | master | toggle Claude on/off (no arg = toggle); persisted to `.env` as `CLAUDE_ENABLED`. Master can still force Claude by saying "claude" in the message even when off. |
| `/info` | master | bot details: models, access counts, uptime, active sessions, Whisper device |
| `/reset` | master | clear caller's context (Claude session + Ollama history) |
| `/allow <id>` | master | promote a user to guest — live, and persisted to `.env` |
| `/deny <id>` | master | remove a guest — live, wipes their context, persisted to `.env` |
| `/reboot` | master | restart the bot via a transient systemd timer |
| `/remote [stop]` | master | inicia/encerra sessão `claude remote-control`; envia a URL de acesso via Telegram |
| `/id` | anyone | show caller's Telegram ID + tier |
| `/help` | auth | master: config commands; guest: limited help |
| `/ajuda` `/start` | auth | usage examples |

`/allow` and `/deny` mutate the in-memory sets (no downtime) **and** rewrite only
the `TELEGRAM_GUEST_IDS` line in `.env` via `_persist_guest_ids()`; `/deny` also
clears the removed guest's Claude session and Ollama history. Master IDs are
managed manually: edit `TELEGRAM_USER_ID` in `.env`, then `/reboot`.

### Routing logic (`route_and_reply`)

1. Message contains the word **"claude"** → forced to the Claude CLI (master only; guests always respect `CLAUDE_ENABLED`).
2. Else the local model acts as **router** (`ROUTER_PROMPT`, TASK vs CHAT):
   TASK = needs tools / system / real-time internet data → Claude CLI;
   CHAT = static knowledge / conversation → Ollama answers locally.
3. If the local answer trips `_cannot_answer` (markers in `_CANNOT_MARKERS`,
   PT+EN, e.g. "não tenho acesso", "real-time", weather/training-cutoff phrases)
   → **escalate** the same question to Claude (same tier).
4. Router error → default to Claude.
5. If `CLAUDE_ENABLED=false`, steps 1–4 only run for master with "claude" in message; everyone else stays on Ollama with no escalation.

Each reply is prefixed with an emoji marking who answered (no model name shown):
**👾 = Claude**, **⚡️ = local model** (`EMOJI_CLAUDE` / `EMOJI_LOCAL`).

Per-user state: each user keeps their own Claude session (resumed via `--resume`)
and their own Ollama history (last ~20 exchanges, `num_ctx=8192`). A global
`_session_lock` serializes Claude calls (one turn at a time).

Model selection: master → Claude CLI default (no `--model`); guest → `GUEST_MODEL`
(`.env`, default `sonnet`, switchable with `/model`); local replies → `OLLAMA_MODEL`
(`.env`, switch via `.env` + restart — there is no runtime command for it).

### Editing the bot (incl. via Telegram / Marvin itself)

The Claude CLI subprocess runs from `$WORKSPACE/bot/`, so `bot/CLAUDE.md` (not
the root `CLAUDE.md`) is auto-loaded — it contains only the minimal homelab
context the bot needs (service names/ports, docker compose path). This keeps
Claude session context lean (~200 tokens vs ~5 000 for the root file). To change behavior:

1. Edit `bot/bot.py` (all logic is there).
2. Apply: `systemctl --user restart telegram-bot` — or `/reboot` from Telegram
   (master). `/reboot` uses a transient `systemd-run --on-active=1` timer so the
   restart survives the dying process.
3. **Verify the logs** after restart — a bad edit crash-loops the service.

When Marvin is asked to modify itself, the safe sequence is: edit → `/reboot` →
confirm the next message gets a reply. If it goes silent, the edit broke startup;
check `journalctl --user -u telegram-bot` and revert.
