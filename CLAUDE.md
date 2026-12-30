# CLAUDE.md

Docker Compose media server stack. 11 containers na stack principal (`media_net`); observabilidade (`--profile observability`), `postgres_lab` (`manual`) e `cloudflared` (`cloudflare`) são profiles opcionais. Projetos em `projects/` (kazari, mockingbird, timetracker, immich, calibre) têm compose próprio. Bot Telegram (Marvin), Tailscale e `cloudflared` (systemd do sistema) rodam no **host**.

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
| Bazarr | 6767 | bazarr.lab |
| qBittorrent | 8080 | qbit.lab |
| Jellyfin | 8096 | jellyfin.lab |
| Homarr | 7575 | home.lab |
| Pi-hole | 53 / 8053 | pihole.lab |
| Immich (`projects/immich`) | 2283 | immich.lab |
| Calibre-Web (`projects/calibre`) | 8083 | livros.lab |
| Portainer | 9000 | — |
| nginx-proxy | 80 / 443 | — |

## .env — variáveis-chave

`PUID`/`PGID`, `TZ=America/Sao_Paulo`, `LOCAL_IP`/`SERVER_IP` (IP LAN atual, mantido pelo timer), `TAILSCALE_IP`, `LAN_DOMAINS`/`LAN_DOMAINS_PUBLIC` (domínios próprios no DNS da casa).
Instalação: `SERVICOS` (o que foi escolhido) e `COMPOSE_PROFILES` (calculado dele), `DRI_DEVICE`/`VIDEO_GID`/`RENDER_GID` (GPU), `QBITTORRENT_*`, `OPENSUBTITLES_*`.
Segredos: `PIHOLE_PASSWORD`, `CLOUDFLARE_TUNNEL_TOKEN`, `HOMARR_SECRET_KEY`.
Bot: `TELEGRAM_TOKEN`, um `TELEGRAM_USER_ID`, `WHISPER_MODEL`.
APIs opcionais: `JELLYFIN_API_KEY`, `BAZARR_API_KEY`.

## Instalador

`setup.sh` pergunta os serviços, grava `.env` e chama `instalador/provisionar.py`, que liga Prowlarr, Radarr, Sonarr, Bazarr e qBittorrent pelas APIs, ajusta o Immich e troca a senha de fábrica do Calibre-Web. Os dois podem ser repetidos: só acrescentam o que falta. Os serviços do compose principal são perfis (`filmes`, `rede`, `homarr`, `portainer`, `flaresolverr`, `observability`, `cloudflare`), ativados por `COMPOSE_PROFILES`; passar `--profile` na linha de comando ignora essa variável.

## O que é local

Fora do git, por ter endereços próprios: `.env`, `config/nginx-proxy/conf.d/projects.conf`, `config/pihole/`, `projects/projetos.json` (projetos no Marvin), `observability/prometheus/alvos/` e `CLAUDE.local.md`. Todos entram no `backup.sh`. **Nunca escrever IP, domínio ou nome próprio em arquivo versionado.**

## Segredos & git

`.env`, `config/`, `media/`, `downloads/` — todos no `.gitignore`. `docker-compose.yml` usa apenas `${VAR}`, nunca valores literais.

## API keys dos serviços

Auto-geradas na primeira boot em `config/<svc>/config.xml` (`<ApiKey>`) ou `config/bazarr/config/config.yaml` (`apikey`).

```bash
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"
```

## Segurança de rede

As portas publicadas pelo Compose usam interfaces IPv4 genéricas e não são publicadas em IPv6. Um timer de usuário detecta a mudança de rota e atualiza `LOCAL_IP`/`SERVER_IP` e o DNS LAN do Mockingbird, reiniciando apenas o Pi-hole quando necessário. Nome desconhecido em 80/443 redireciona para `home.lab`. O firewall do host/roteador continua sendo o controle de acesso entre redes.

## Backup e timers do host

Timers systemd de usuário (`~/.config/systemd/user/`, linger ativo):

- `homelab-backup.timer` — 04:00 diário, roda `backup.sh` → `~/backups/homelab/<data>/` (7 dias). Inclui `pg_dumpall` do Mockingbird e do Immich, `config/` (sem metadados do Jellyfin e listas do Pi-hole), `.env`, `bot/`, `observability/` e `projects/*/{.env,data}`. **Não inclui** `media/`, `downloads/` nem as fotos do Immich (`projects/immich/library`, ~31 GB). Fica no mesmo disco: copiar para disco externo/nuvem para proteger contra falha do disco.
- `media-local-ip.timer` — a cada 30 s, `update-local-ip.sh --apply`.

## Immich (fotos)

Compose próprio em `projects/immich` (versionado; o `.env` é local; v3 fixada; atualizar uma versão principal por vez, lendo as notas da release). Substituiu o Nextcloud (removido em 2026-12-03; dump final em `~/backups/nextcloud-removido-2026-12-03/`). Backup do iPhone pelo app do Immich. Biblioteca em `projects/immich/library` (template `{{y}}/{{MM}}`), **fora do `backup.sh`** — só o dump do Postgres entra.

Máquina fraca (i5-4260U): `mem_limit` em todos os containers, concorrência 1 em thumbnails/IA, OCR e transcodificação de vídeo **desligados** (config salva no banco, tabela `system_metadata`, chave `system-config`). A GPU Haswell não acelera a IA (OpenVINO) nem decodifica HEVC.

## Livros (Calibre-Web Automated)

Guia do serviço: `livros/README.md`.

Compose próprio em `projects/calibre` (versionado; o `.env` é local; v4.0.8 fixada; a 5.x reescreveu o app — fazer backup e ler as notas antes de migrar). Biblioteca em `data/library`, incluída no `backup.sh`. Arquivos em `data/ingest` são **apagados** após a importação.

Marvin: `/livros on|off|status`; livro enviado como documento (até 20 MB) é importado e ganha o botão **Enviar ao Kindle**. O bot entra no site com `CWA_ADMIN_PASSWORD` de `projects/calibre/.env`: ao trocar a senha do admin no site, atualizar o arquivo também. SMTP em `/admin/mailsettings` (Gmail com senha de app); e-mail do Kindle no perfil do admin.

**Revisão automática:** `livros/auto.py` (serviço de usuário `livros-revisao`) revisa cada livro novo com o Codex, confere e avisa pelo Marvin, com dúvidas respondidas no Telegram. Bot e serviço conversam por arquivos em `projects/calibre/data/revisao`. Testes: `python3 livros/testes.py`; reiniciar o serviço após editar `auto.py` ou `revisar.py`.

**Livro novo ou pedido de revisão:** seguir `livros/COMO_REVISAR.md` (padrão de falas, sumário e metadados; ferramenta `livros/revisar.py`; backup e cópia antes de mexer).

Busca automática de metadados **desligada**: ela associou *Dom Casmurro* a outro livro. Corrigir manualmente pelo site.

## Regras de áudio e legenda (filmes e séries)

**Áudio:** dual audio só se a dublagem for PT-BR. No Sonarr e no Radarr, os custom formats `Dub estrangeira (não PT-BR)` e `Dual/Multi sem PT-BR` valem −10000 em todos os perfis (score mínimo 0). Numa instalação nova, o `instalador/provisionar.py` cria todos (regras em `instalador/formatos.json`).

**Legenda, nesta ordem:** (1) embutida em PT-BR → não baixar externa; (2) senão, conferir se a baixada é do episódio certo e está no tempo; (3) sem uma correta, traduzir a inglesa embutida, mantendo-a. O Bazarr já faz o passo 1, mas o 2 é manual: ele aceitou legenda de outro filme e outras com até 48 s de desvio, mesmo com score acima de 93%.

**Conferir sincronia:** comparar os tempos com uma legenda embutida ou oficial do mesmo vídeo. Desvio constante → deslocar; desvio que muda ao longo do episódio (cortes diferentes) → realinhar por trecho.

**Sonarr — temporadas antigas:** só o RSS roda sozinho; usar **Search Monitored** ao adicionar a série. `upgradeAllowed` está desligado: ter um único episódio da temporada faz o pacote ser recusado com "Existing file meets cutoff" (enviar pela busca interativa; o episódio existente pode ser **substituído**, e não há lixeira configurada). Pacotes de várias temporadas também são recusados: enviar escolhendo os episódios.

**Bazarr:** único provedor `opensubtitlescom`, com limite diário; ao estourar, volta sozinho em algumas horas.

## Hardware transcoding (Jellyfin)

Intel VAAPI/QSV via `/dev/dri`, GIDs `44` (video) e `992` (render). **HEVC encode não suportado**; H264 só em modo CQP (`-qp 26` alta qualidade, `-qp 28` menor). `encode_light.sh` cria versão leve de filmes pesados.

## DNS `.lab` + nginx-proxy

Pi-hole resolve `*.lab` → `TAILSCALE_IP` via `config/pihole/etc-dnsmasq.d/02-lab.conf` (gerado pelo `setup.sh`; sem Tailscale, vale o `LOCAL_IP`, em `99-runtime-lan.conf`). nginx-proxy roteia por `Host` header para os containers. Para adicionar serviço: novo bloco `server` em `config/nginx-proxy/conf.d/default.conf` + `docker compose restart nginx-proxy`.

Projetos públicos (`projects.conf`, local e fora do git) usam `real_ip` (IP do visitante vindo do Cloudflare Tunnel) e `$client_proto`; apps Node usam `trust proxy 1`. Modelo de projeto novo em `projects/_template` (Node 24, sem root, `mem_limit`, `.dockerignore`).

**Gotchas:** qBittorrent exige `Host qbittorrent:8080` (não `$host`) — senão 401/CSRF. Homarr (v2, `homarr-labs`, dados em `config/homarr/appdata`) precisa de `HOSTNAME=0.0.0.0` no compose e de `HOMARR_SECRET_KEY` fixa no `.env`; sem navegador, conta admin via `docker exec homarr homarr recreate-admin -u <user>`.

Sem Tailscale na LAN: usar o IP atual (`LOCAL_IP` no `.env`; é dinâmico, não escrever nos guias) com a porta, ex.: `http://<LOCAL_IP>:8096`.

FlareSolverr não publica porta: só o Prowlarr o usa, via `http://flaresolverr:8191` (indexers com tag `1`).

## Tailscale

Host: nó `homelab`, IP em `TAILSCALE_IP`. Subnet router `192.168.0.0/24`. SSH habilitado. Ethernet `enp3s0f0` (métrica 100, preferida) e Wi-Fi `wlp2s0` (métrica 600, failover); as portas principais não dependem dos IPs DHCP dessas interfaces.

## Bot Telegram (Marvin)

Roda como **systemd user service no host** (`~/.config/systemd/user/telegram-bot.service`), não no Docker. Todo o código em `bot/bot.py`.

```bash
journalctl --user -u telegram-bot -f   # logs (ver depois de qualquer restart)
systemctl --user restart telegram-bot  # aplicar mudanças
systemctl --user status telegram-bot
```

**Atenção:** erro de sintaxe causa crash-loop a cada 10s. Sempre conferir logs após restart.

### Acesso e modelo

O bot aceita exatamente um `TELEGRAM_USER_ID`; configuração vazia, inválida ou múltipla fecha o acesso. Um filtro global (`gate`, grupo -1) ignora em silêncio qualquer outro usuário, grupo ou canal — sem resposta e sem menu de comandos; só o chat privado do administrador é atendido.

Mensagens usam Codex GPT-6 Luna em sessão efêmera, sandbox somente leitura, raciocínio baixo, timeout de três minutos e intervalo de 15 segundos. Comandos administrativos predefinidos exigem o ID autorizado.

Whisper (`WHISPER_MODEL`, padrão `small`, CPU int8) é carregado **sob demanda** no primeiro áudio (~2 s) e descarregado após 10 min sem uso (`WHISPER_IDLE_S`), com `malloc_trim` para devolver a memória: bot ocioso ~40 MB, transcrevendo ~650 MB.

`/desktop on|off|status` liga/desliga a interface gráfica (GDM). O host inicia em modo texto (`multi-user.target`, economiza ~600–900 MB); `/etc/sudoers.d/marvin-desktop` libera sem senha só `systemctl start|stop gdm`. Pelo teclado local: login no tty1 e `sudo systemctl start gdm`.

### Config `.env` vs unit systemd

Unit fixa `WORKSPACE` e `LD_LIBRARY_PATH`; demais opções vivem no `.env`. O Codex CLI é encontrado em `~/.local/bin/codex` e usa a autenticação do usuário.

### Editar o bot

1. Editar `bot/bot.py`
2. `systemctl --user restart telegram-bot` ou `/reboot` pelo Telegram
3. Conferir logs — edição ruim causa crash-loop

O bot não inicia subprocessos de Claude; somente o ID administrador configurado pode usar o assistente.
