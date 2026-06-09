# Guia de Utilização — Media Server

Stack em Linux/Docker. O host fica na LAN por **ethernet `192.168.0.11`** (Wi-Fi
`192.168.0.14` é fallback). Acesso recomendado: **Tailscale ligado + nomes `.lab`**
(funcionam em casa e fora). O painel central é o **Homarr** em `http://home.lab`.

---

## Acesso rápido

Com **Tailscale** ligado no dispositivo, use os nomes `.lab` (sem porta). Sem
Tailscale, na LAN, use o IP direto com a porta.

| Serviço | Nome (`.lab`, via Tailscale) | LAN direto |
|---|---|---|
| **Homarr** (dashboard) | http://home.lab | http://192.168.0.11:7575 |
| **Jellyfin** | http://jellyfin.lab | http://192.168.0.11:8096 |
| **Plex** | http://plex.lab/web | http://192.168.0.11:32400/web |
| **Nextcloud** | https://nextcloud.lab | http://192.168.0.11:8181 |
| **Prowlarr** | http://prowlarr.lab | http://192.168.0.11:9696 |
| **Radarr** | http://radarr.lab | http://192.168.0.11:7878 |
| **Sonarr** | http://sonarr.lab | http://192.168.0.11:8989 |
| **Lidarr** | http://lidarr.lab | http://192.168.0.11:8686 |
| **Bazarr** | http://bazarr.lab | http://192.168.0.11:6767 |
| **qBittorrent** | http://qbit.lab | http://192.168.0.11:8080 |
| **Pi-hole** | http://pihole.lab | http://192.168.0.11:8053/admin |
| **Portainer** | — | http://192.168.0.11:9000 |

> Como os `.lab` funcionam: o Pi-hole resolve `*.lab` → IP Tailscale do servidor e
> o nginx-proxy roteia por nome. Detalhes em `CLAUDE.md` → "Local domain names".
> Se você tiver o Cloudflare Tunnel configurado, há também acesso por domínio
> público (veja `SETUP_GUIDE.md` → Fase 8a).

---

## API Keys

As API keys são geradas automaticamente e ficam nos arquivos de config de cada serviço (não versionados). Para consultar:

```bash
# Radarr
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"

# Sonarr
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/sonarr/config.xml').getroot().find('ApiKey').text)"

# Bazarr
grep apikey ./config/bazarr/config/config.yaml
```

---

## Credenciais

Todas as senhas ficam no arquivo `.env` (não versionado). Consulte o `.env` local ou o `.env.example` para ver quais variáveis são necessárias.

- Serviços *arr (Radarr, Sonarr, etc.): `admin` / senha definida no setup
- qBittorrent: `docker logs qbittorrent | grep -i password` para ver a senha temporária do primeiro boot
- Plex: vinculado à conta Google via app.plex.tv

---

## Fluxo completo — do torrent ao streaming

```
qBittorrent baixa → Radarr/Sonarr importa → Jellyfin/Plex exibe → Bazarr adiciona legenda pt-BR
```

1. Adicione um filme no **Radarr** ou série no **Sonarr**
2. O \*arr encontra o torrent via **Prowlarr** e envia para o **qBittorrent** (categoria `radarr` ou `sonarr`)
3. Download vai para `/downloads/` (incompletos ficam em `/downloads/incomplete/`)
4. Ao concluir, o \*arr importa para `/media/filmes/` ou `/media/series/` e deleta o download
5. **Jellyfin** e **Plex** detectam o arquivo novo (scan automático ou manual)
6. **Bazarr** detecta o novo título e baixa legenda em **pt-BR**

Tempo estimado após download: ~5–10 minutos para import + legenda.

---

## Homarr — Dashboard

**Link:** http://home.lab (ou http://192.168.0.11:7575)

Painel central com atalhos e status de todos os serviços. Os tiles já estão
configurados: cada um faz o **status check** pelo nome do container (rede Docker
interna) e o **clique** abre o nome `.lab`. Para adicionar/editar tiles, use a
própria interface (modo de edição no canto superior). Se um tile aparecer com
erro de conexão, confira que a URL de ping usa o nome do container (ex:
`http://radarr:7878`) e não `localhost`.

---

## Prowlarr — Gerenciador de indexadores

**Link:** http://192.168.0.11:9696

Ponto central que conecta os indexadores ao Radarr, Sonarr e Lidarr.

- **Settings → Apps** — adicionar Radarr, Sonarr e Lidarr com suas API Keys
- **Indexers** — adicionar indexadores e sincronizar com os \*arrs
- Settings → Apps → todos devem mostrar status verde

---

## Radarr — Automação de filmes

**Link:** http://192.168.0.11:7878

**Adicionar um filme:**
1. Clique em **+ Add Movies** → pesquise o título
2. Escolha **Quality Profile** e **Root Folder** (`/movies`)
3. Clique em **Add Movie**

**Configurações ativas:**
- Perfil **HD - 720p/1080p** (sem CAM/cinema). Releases de gravação de cinema
  (CAM, TS, TELECINE, SCR, R5, WORKPRINT) são bloqueados pela qualidade não
  permitida + custom format `Cam/Bootleg` (score -10000). Detalhes em `CLAUDE.md`
  → "Download quality policy".
- Limite de tamanho: **85 MB/min** (~10 GB para 120 min)
- Auto-delete de download após import: ativo
- Lista Letterboxd sincronizando automaticamente (também no perfil HD 720p/1080p)

**Conectar qBittorrent** (Settings → Download Clients):
- Host: `qbittorrent` | Porta: `8080` | Categoria: `radarr`

---

## Sonarr — Automação de séries

**Link:** http://192.168.0.11:8989

**Adicionar uma série:**
1. Clique em **+ Add Series** → pesquise o título
2. Escolha **Quality Profile** e **Root Folder** (`/tv`)
3. Clique em **Add Series**

**Conectar qBittorrent:** Host: `qbittorrent` | Porta: `8080` | Categoria: `sonarr`

---

## Lidarr — Automação de músicas

**Link:** http://192.168.0.11:8686

Adicionar artista: **+ Add Artist** → pesquise → escolha Quality Profile e Root Folder (`/music`).

---

## Bazarr — Legendas automáticas (pt-BR)

**Link:** http://192.168.0.11:6767

**Configuração atual:**
- Idioma: pt-BR
- Provedores ativos: **opensubtitlescom** + **subf2m**
- Legendas salvas com código de idioma no nome (ex: `Filme.pt-BR.srt`)

**Forçar download para um título:**
Vá em Movies ou Episodes → encontre o título → clique no ícone de legenda → **Search**

**Sincronizar legenda fora do tempo:**
```bash
docker exec bazarr ffs "/movies/<pasta>/<video>.mkv" \
  -i "/movies/<pasta>/<legenda>.pt-BR.srt" \
  -o "/movies/<pasta>/<legenda>.pt-BR.srt"
```

---

## qBittorrent — Cliente de download

**Link:** http://192.168.0.11:8080

- Downloads completos: `/downloads/`
- Downloads incompletos: `/downloads/incomplete/`
- Porta BitTorrent: `6881`
- Categorias: `radarr` → filmes, `sonarr` → séries

Para resetar senha: pare o container, delete `config/qbittorrent/qBittorrent/qBittorrent.conf` e reinicie.

---

## Jellyfin — Media server principal

**Link público:** https://jellyfin.seudominio.com.br
**Link LAN:** http://192.168.0.11:8096

**Bibliotecas:**
- Filmes → `/media/filmes`
- Séries → `/media/series`
- Músicas → `/media/musicas`

**Transcodificação por hardware:** Intel VAAPI via `/dev/dri` (Intel UHD 630)
- Ativar em: Settings → Playback → Transcoding → VA-API

**App em TV/celular:** use o app Jellyfin, adicione servidor com IP `192.168.0.14` porta `8096`.

---

## Plex — Media server alternativo

**Link público:** https://plex.seudominio.com.br
**Link LAN:** http://192.168.0.11:32400/web

Vinculado à conta Plex via Google. Para assistir remotamente: use o app Plex ou acesse app.plex.tv — o relay do Plex funciona gratuitamente sem precisar de port forwarding.

**Config** fica em `config/plex/` (mapeado no docker-compose, diferente da versão anterior que usava volume nomeado).

---

## Nextcloud — Drive self-hosted

**Link público:** https://nextcloud.seudominio.com.br
**Link LAN:** http://192.168.0.11:8181

Dados armazenados em `./nextcloud_data/` (não versionado).

**App mobile:** Android e iOS — configure com `nextcloud.seudominio.com.br` ou `192.168.0.11:8181`.

**Comandos de manutenção:**
```bash
docker exec -u www-data nextcloud php occ status
docker exec -u www-data nextcloud php occ files:scan --all
docker exec -u www-data nextcloud php occ maintenance:mode --on
```

---

## Pi-hole — DNS com bloqueio de anúncios

**Link:** http://192.168.0.11:8053/admin

Bloqueia anúncios e trackers no nível de DNS para todos os dispositivos da rede.

**Para ativar na rede toda:**
- Via Tailscale (recomendado, sem mexer no roteador): no painel admin → DNS →
  adicione o IP Tailscale do servidor como nameserver. Para só os nomes `.lab`,
  use **split DNS** (Restrict to domain → `lab`); para ad-block em tudo, use como
  nameserver global.
- Via roteador (se você tiver acesso): defina o IP do servidor como DNS primário.

**Listas de bloqueio recomendadas** (Settings → Adlists):
- `https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts`

---

## Bot do Telegram — Marvin

Assistente do homelab pelo Telegram. Roda no host como serviço systemd de usuário
(`telegram-bot`), **fora do compose**.

**O que faz:**
- Responde perguntas: roteia entre o **modelo local** (Ollama, rápido — emoji ⚡️)
  e o **Claude Code** (tarefas no sistema / internet — emoji 👾).
- Transcreve **áudios** (Whisper) e responde.
- Comandos de manutenção (master): `/status`, `/logs <svc>`, `/restart <svc>`,
  `/info`, `/model <haiku|sonnet|opus>` (modelo dos convidados), `/reset`,
  `/allow <id>` e `/deny <id>` (libera/remove convidado), `/reboot`.

**Níveis de acesso:** master (você, acesso total) · convidado (Claude Sonnet
limitado, só web, sem arquivos) · desconhecido (só `/id`). Cada usuário tem
sessão e memória próprias.

**Operação:**
```bash
systemctl --user restart telegram-bot      # aplicar mudanças no bot.py
journalctl --user -u telegram-bot -f        # logs
```
Detalhes completos: **`bot/README.md`** e `CLAUDE.md` → "Telegram bot (Marvin)".

---

## Comandos do dia a dia

```bash
# Status de todos os containers
docker compose ps

# Logs em tempo real
docker compose logs -f <serviço>

# Reiniciar um serviço
docker compose restart <serviço>

# Parar tudo
docker compose down && docker compose up -d
```

---

## Troubleshooting rápido

**Filme não aparece no Jellyfin/Plex:**
```bash
ls -lh media/filmes/
docker compose restart jellyfin plex
# Depois: Settings → Libraries → Scan
```

**Legenda não baixa:**
```bash
docker compose logs bazarr | tail -30
# Verificar: Bazarr → Settings → Providers → status dos provedores
```

**Download não importa para o Radarr:**
```bash
docker compose logs radarr | grep -i "import\|error" | tail -20
# Verificar: Radarr → Activity → Queue
```

**Permissões quebradas:**
```bash
sudo chown -R $USER:$USER media/ downloads/
sudo chmod -R 755 media/ downloads/
docker compose restart radarr sonarr jellyfin
```
