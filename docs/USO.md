# Guia de Utilização — Media Server

Homelab v2 no **Mac mini 7,1** com Ubuntu 24.04 e Docker. Ethernet é a rota
preferida; Wi-Fi é fallback. O watcher atualiza o DNS local após mudanças de IP. Acesso recomendado: **Tailscale ligado + nomes `.lab`**
(funcionam em casa e fora). O painel central é o **Homarr** em `http://home.lab`.

---

## Acesso rápido

Com **Tailscale** ligado no dispositivo, use os nomes `.lab` (sem porta). Sem
Tailscale, na LAN, use o IP direto com a porta.

> **`IP_DO_SERVIDOR`:** o IP da rede local é dinâmico e pode mudar, por isso não
> fica escrito aqui. Para ver o atual, rode no servidor, na pasta do projeto:
> `grep ^LOCAL_IP= .env` (o valor é atualizado sozinho).

| Serviço | Nome (`.lab`, via Tailscale) | LAN direto |
|---|---|---|
| **Homarr** (dashboard) | http://home.lab | http://IP_DO_SERVIDOR:7575 |
| **Jellyfin** | http://jellyfin.lab | http://IP_DO_SERVIDOR:8096 |
| **Immich** (fotos) | http://immich.lab | http://IP_DO_SERVIDOR:2283 |
| **Calibre-Web** (livros) | http://livros.lab | http://IP_DO_SERVIDOR:8083 |
| **Prowlarr** | http://prowlarr.lab | http://IP_DO_SERVIDOR:9696 |
| **Radarr** | http://radarr.lab | http://IP_DO_SERVIDOR:7878 |
| **Sonarr** | http://sonarr.lab | http://IP_DO_SERVIDOR:8989 |
| **Bazarr** | http://bazarr.lab | http://IP_DO_SERVIDOR:6767 |
| **qBittorrent** | http://qbit.lab | http://IP_DO_SERVIDOR:8080 |
| **Pi-hole** | http://pihole.lab | http://IP_DO_SERVIDOR:8053/admin |
| **Portainer** | — | http://IP_DO_SERVIDOR:9000 |

> Como os `.lab` funcionam: o Pi-hole resolve `*.lab` → IP Tailscale do servidor e
> o nginx-proxy roteia por nome. Detalhes em `CLAUDE.md` → "Local domain names".
> Se você tiver o Cloudflare Tunnel configurado, há também acesso por domínio
> público (veja [`INSTALACAO.md`](INSTALACAO.md) → Cloudflare Tunnel).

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

---

## Fluxo completo — do torrent ao streaming

```
qBittorrent baixa → Radarr/Sonarr importa → Jellyfin exibe → Bazarr adiciona legenda pt-BR
```

1. Adicione um filme no **Radarr** ou série no **Sonarr**
2. O \*arr encontra o torrent via **Prowlarr** e envia para o **qBittorrent** (categoria `radarr` ou `sonarr`)
3. Download vai para `/downloads/` (incompletos ficam em `/downloads/incomplete/`)
4. Ao concluir, o \*arr importa para `/media/filmes/` ou `/media/series/` e deleta o download
5. **Jellyfin** detecta o arquivo novo (scan automático ou manual)
6. **Bazarr** detecta o novo título e baixa legenda em **pt-BR**

Tempo estimado após download: ~5–10 minutos para import + legenda.

---

## Homarr — Dashboard

**Link:** http://home.lab (ou http://IP_DO_SERVIDOR:7575)

Painel central com atalhos e status de todos os serviços. Os tiles já estão
configurados: cada um faz o **status check** pelo nome do container (rede Docker
interna) e o **clique** abre o nome `.lab`. Para adicionar/editar tiles, use a
própria interface (modo de edição no canto superior). Se um tile aparecer com
erro de conexão, confira que a URL de ping usa o nome do container (ex:
`http://radarr:7878`) e não `localhost`.

---

## Prowlarr — Gerenciador de indexadores

**Link:** http://IP_DO_SERVIDOR:9696

Ponto central que conecta os indexadores ao Radarr e Sonarr.

- **Settings → Apps** — adicionar Radarr e Sonarr com suas API Keys
- **Indexers** — adicionar indexadores e sincronizar com os \*arrs
- Settings → Apps → todos devem mostrar status verde

---

## Radarr — Automação de filmes

**Link:** http://IP_DO_SERVIDOR:7878

**Adicionar um filme:**
1. Clique em **+ Add Movies** → pesquise o título
2. Escolha **Quality Profile** e **Root Folder** (`/movies`)
3. Clique em **Add Movie**

**Configurações ativas:**
- Perfil **HD - 720p/1080p** (sem CAM/cinema). Releases de gravação de cinema
  (CAM, TS, TELECINE, SCR, R5, WORKPRINT) são bloqueados pela qualidade não
  permitida + custom format `Cam/Bootleg` (score -10000).
- Dual audio só com dublagem **PT-BR**; outras dublagens são recusadas (vale também
  no Sonarr). Detalhes em `CLAUDE.md` → "Regras de áudio e legenda".
- Limite de tamanho: **85 MB/min** (~10 GB para 120 min)
- Auto-delete de download após import: ativo
- Lista Letterboxd sincronizando automaticamente (também no perfil HD 720p/1080p)

**Conectar qBittorrent** (Settings → Download Clients):
- Host: `qbittorrent` | Porta: `8080` | Categoria: `radarr`

---

## Sonarr — Automação de séries

**Link:** http://IP_DO_SERVIDOR:8989

**Adicionar uma série:**
1. Clique em **+ Add Series** → pesquise o título
2. Escolha **Quality Profile** e **Root Folder** (`/tv`)
3. Marque **Start search for missing episodes** (sem isso, só episódios novos são baixados)
4. Clique em **Add Series**

**Conectar qBittorrent:** Host: `qbittorrent` | Porta: `8080` | Categoria: `sonarr`

---

## Bazarr — Legendas automáticas (pt-BR)

**Link:** http://IP_DO_SERVIDOR:6767

**Configuração atual:**
- Idioma: pt-BR
- Provedor ativo: **opensubtitlescom** (tem limite diário de downloads)
- Se o vídeo já tem legenda PT-BR embutida, nada é baixado
- A legenda baixada pode vir errada ou fora de tempo: conferir (regras em `CLAUDE.md` → "Regras de áudio e legenda")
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

**Link:** http://IP_DO_SERVIDOR:8080

- Downloads completos: `/downloads/`
- Downloads incompletos: `/downloads/incomplete/`
- Porta BitTorrent: `6881`
- Categorias: `radarr` → filmes, `sonarr` → séries

Para resetar senha: pare o container, delete `config/qbittorrent/qBittorrent/qBittorrent.conf` e reinicie.

---

## Jellyfin — Media server principal

**Acesso remoto (só via Tailscale):** http://jellyfin.lab ou http://IP_DO_TAILSCALE:8096
**Link LAN:** http://IP_DO_SERVIDOR:8096

**Bibliotecas:**
- Filmes → `/media/filmes`
- Séries → `/media/series`
- Músicas → `/media/musicas`

**Transcodificação por hardware:** Intel VAAPI via `/dev/dri` (Intel UHD 630)
- Ativar em: Settings → Playback → Transcoding → VA-API

**App em TV/celular:** use o app Jellyfin, adicione servidor com IP `IP_DO_SERVIDOR` porta `8096`. Se o app parar de conectar,
o IP pode ter mudado: confira o atual e atualize no app, ou reserve um IP fixo para o
servidor no roteador.

---

## Immich — fotos e vídeos

**Link:** http://immich.lab (Tailscale) · **LAN:** http://IP_DO_SERVIDOR:2283

Substituiu o Nextcloud em 2026-12-03. Compose em `projects/immich/`, fotos em
`projects/immich/library/` (pastas ano/mês, **fora do backup diário**).

**App mobile:** Immich (iOS/Android) com backup automático. Em *Configurações →
Rede*, use o IP da LAN em casa e `immich.lab` fora (via Tailscale).

```bash
cd projects/immich && docker compose ps        # status
docker compose logs -f immich-server           # logs
```

---

## Calibre-Web — livros e Kindle

**URL:** http://livros.lab

- **Adicionar:** enviar o EPUB pelo site ou mandar o arquivo (até 20 MB) para o Marvin.
- **Revisão automática:** todo livro novo é revisado sozinho. O Marvin avisa o que mudou e pergunta o que ficou em dúvida.
- **Mandar ao Kindle:** botão **Enviar ao Kindle** no Marvin ou o ícone de envio na página do livro.
- **Ligar e desligar:** `/livros on`, `/livros off` e `/livros status` no Marvin.
- **Livro corrigido:** a cópia que já está no Kindle não se atualiza; excluir de lá e enviar de novo.

Guia completo (estrutura, configuração, backup e problemas comuns): [`livros/README.md`](../livros/README.md).

---

## Pi-hole — DNS com bloqueio de anúncios

**Link:** http://IP_DO_SERVIDOR:8053/admin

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
- Responde pelo Codex CLI GPT-6 Luna em sandbox somente leitura.
- Transcreve áudios com Whisper.
- Aceita somente o ID único configurado em `TELEGRAM_USER_ID`; outros usuários podem consultar apenas o próprio `/id`.
- Disponibiliza comandos de manutenção protegidos por autorização.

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

**Filme não aparece no Jellyfin:**
```bash
ls -lh media/filmes/
docker compose restart jellyfin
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
