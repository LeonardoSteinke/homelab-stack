# 🏠 HomeLab

> Stack self-hosted de **streaming de mídia, downloads automatizados, legendas e
> armazenamento pessoal** — orquestrada com Docker Compose, com um **assistente de
> Telegram (Marvin)** e acesso remoto por **Tailscale**.

Você adiciona um filme ou série; o resto acontece sozinho: o sistema encontra,
baixa, organiza, busca legenda em pt-BR e disponibiliza pra assistir — em casa ou
de qualquer lugar, sem abrir portas no roteador.

<p align="center">
  <img alt="Docker" src="https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white">
  <img alt="Linux" src="https://img.shields.io/badge/Linux-FCC624?logo=linux&logoColor=black">
  <img alt="Tailscale" src="https://img.shields.io/badge/Tailscale-VPN-242424?logo=tailscale&logoColor=white">
  <img alt="Jellyfin" src="https://img.shields.io/badge/Jellyfin-00A4DC?logo=jellyfin&logoColor=white">
  <img alt="Telegram Bot" src="https://img.shields.io/badge/Bot-Marvin-26A5E4?logo=telegram&logoColor=white">
</p>

---

## ✨ Destaques

- 🎬 **Pipeline completo** — do torrent ao streaming, automático (Prowlarr → *arr → qBittorrent → Jellyfin/Plex → Bazarr).
- 🔗 **Acesso por nome, sem porta** — `http://jellyfin.lab`, `http://radarr.lab`, dashboard em `http://home.lab` (Pi-hole + reverse proxy).
- 🌐 **Acesso remoto seguro** — Tailscale (VPN), sem abrir portas nem mexer no roteador.
- 🤖 **Marvin** — assistente no Telegram que responde, transcreve áudio e administra o homelab (roteando entre um LLM local e o Claude Code).
- 🎚️ **Qualidade controlada** — só 720p/1080p, com bloqueio de releases de cinema (CAM/TS/TELECINE…).
- ⚡ **Transcodificação por hardware** — Intel VAAPI/QSV no Jellyfin.
- 🔒 **Versionável com segurança** — segredos, mídia e dados ficam fora do git.

---

## 🔄 Como funciona

```mermaid
flowchart LR
    U([👤 Você]) -->|adiciona título| ARR[Radarr / Sonarr / Lidarr]
    ARR -->|busca| PROW[Prowlarr<br/>indexadores]
    PROW -->|envia torrent| QB[qBittorrent]
    QB -->|download concluído| ARR
    ARR -->|importa + organiza| MEDIA[(📁 media/)]
    MEDIA --> JF[Jellyfin / Plex]
    MEDIA --> BZ[Bazarr<br/>legendas pt-BR]
    JF -->|stream| TV([📺 TV / celular])
    BZ -.->|.srt| MEDIA
```

Acesso e administração por cima de tudo: **Tailscale** (VPN) + nomes **`.lab`**
(Pi-hole + nginx-proxy) + o bot **Marvin** no Telegram.

---

## 📦 Serviços

| Serviço | Função | `.lab` |
|---|---|---|
| **Prowlarr** | Gerenciador de indexadores | `prowlarr.lab` |
| **Radarr** | Automação de filmes | `radarr.lab` |
| **Sonarr** | Automação de séries | `sonarr.lab` |
| **Lidarr** | Automação de músicas | `lidarr.lab` |
| **Bazarr** | Legendas automáticas (pt-BR) | `bazarr.lab` |
| **qBittorrent** | Cliente de torrent | `qbit.lab` |
| **Jellyfin** | Media server (principal) | `jellyfin.lab` |
| **Plex** | Media server (alternativo) | `plex.lab` |
| **Homarr** | Dashboard | `home.lab` |
| **Nextcloud** | Drive self-hosted | `nextcloud.lab` |
| **Pi-hole** | DNS + ad-block + resolver `.lab` | `pihole.lab` |
| **Portainer** | Gerência de containers | — |
| **Ollama** | LLM local (usado pelo bot) | — |
| **nginx-proxy** | Proxy reverso (`.lab`) | — |
| **cloudflared** | Cloudflare Tunnel opcional (`systemd` no host ou perfil Docker) | — |
| **Grafana + Prometheus + Loki** | Métricas, logs e alertas | `grafana.lab` |

Fora do compose, rodando no host: o **bot Marvin** e o **Tailscale**.

Os alertas de indisponibilidade, CPU, memória, disco, reinícios e atividade web
suspeita são agrupados pelo Alertmanager e enviados ao chat master do Telegram.
Veja [`observability/README.md`](observability/README.md).

O container `cloudflared` fica fora da subida padrão para não conflitar com o
serviço `cloudflared` instalado no host. Para usar a versão Docker, configure
`CLOUDFLARE_TUNNEL_TOKEN` e execute `docker compose --profile cloudflare up -d cloudflared`.

---

## 🚀 Instalação rápida

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git ~/HomeLab
cd ~/HomeLab
cp .env.example .env          # preencha as senhas/tokens
bash setup.sh                 # sobe e provisiona o stack
```

O `setup.sh` gera o `.env`, cria as pastas, sobe os containers e provisiona
Radarr/Sonarr (qualidade, root folder, lista), Pi-hole e Bazarr. Passos
interativos (Plex, Cloudflare, Tailscale) são guiados no terminal.

> **Bot Marvin** (opcional): `cd bot && bash install-host.sh`. Veja
> [`bot/README.md`](bot/README.md).

📖 Guia detalhado: **[`SETUP_GUIDE.md`](SETUP_GUIDE.md)**

---

## 🌐 Acesso

Com **Tailscale** ligado no dispositivo, tudo abre por nome, em casa ou fora:

| | |
|---|---|
| 🧭 Dashboard | **http://home.lab** |
| 🎬 Filmes/Séries | http://jellyfin.lab · http://radarr.lab · http://sonarr.lab |
| 📥 Downloads | http://qbit.lab |
| ☁️ Drive | https://nextcloud.lab |

Na LAN sem Tailscale, use o IP do servidor com a porta (ex.: `http://<ip>:8096`).

📖 Uso no dia a dia: **[`GUIA_UTILIZACAO.md`](GUIA_UTILIZACAO.md)**

---

## 🤖 Marvin — o bot do homelab

Assistente no Telegram inspirado no androide paranoico do *Guia do Mochileiro das
Galáxias*: brilhante, seco e pessimista — mas sempre prestativo.

- Responde perguntas roteando entre um **modelo local** (rápido, ⚡️) e o **Claude
  Code** (tarefas no sistema / internet, 👾).
- Transcreve **mensagens de voz** (Whisper).
- Comandos de manutenção: `/status`, `/logs`, `/restart`, `/info`, `/model`,
  `/allow`, `/deny`, `/reboot`.
- Três níveis de acesso (master / convidado / desconhecido), sessão e memória por
  usuário.

📖 Detalhes: **[`bot/README.md`](bot/README.md)**

---

## 🎚️ Política de qualidade

Configurado para baixar **só 720p/1080p de verdade** e **rejeitar gravações de
cinema** (CAM, TS, TELESYNC, TELECINE, SCR, R5, WORKPRINT) — bloqueio duplo: pela
qualidade não permitida no perfil + um *custom format* com score `-10000`. Teto de
tamanho em 85 MB/min (~10 GB para um filme de 2h).

---

## 📁 Estrutura

```
HomeLab/
├── docker-compose.yml      # todos os serviços
├── setup.sh                # instalação + provisionamento
├── start.sh
├── .env.example            # template (sem segredos)
├── bot/                    # bot do Telegram (Marvin)
├── config/                 # config dos serviços (ignorada, exceto rotas .lab)
├── media/                  # filmes / series / musicas (ignorada)
└── downloads/              # downloads (ignorada)
```

---
## 📚 Documentação

| Arquivo | Para quê |
|---|---|
| [`SETUP_GUIDE.md`](SETUP_GUIDE.md) | Instalar do zero |
| [`GUIA_UTILIZACAO.md`](GUIA_UTILIZACAO.md) | Usar no dia a dia |
| [`bot/README.md`](bot/README.md) | Bot Marvin |
| [`CLAUDE.md`](CLAUDE.md) | Referência técnica / manutenção |
