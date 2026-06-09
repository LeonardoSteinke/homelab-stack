#!/bin/bash
# setup.sh — provisiona o stack completo do Media Server
#
# Uso: bash setup.sh
# Requisitos: Docker, docker compose, python3, sudo

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ─── HELPERS ─────────────────────────────────────────────────────────────────

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; RED='\033[0;31m'; NC='\033[0m'
log()  { echo -e "${GREEN}[✓]${NC} $*"; }
info() { echo -e "${BLUE}[→]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
err()  { echo -e "${RED}[✗]${NC} $*"; exit 1; }

step() {
  echo ""
  echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  echo -e "${BLUE}  $*${NC}"
  echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
}

pause() {
  echo ""
  echo -e "${YELLOW}$*${NC}"
  read -rp "  Pressione Enter quando estiver pronto... " _
}

ask_yes() {
  # Retorna 0 (true) se usuário digitar s/S/y/Y ou Enter
  local prompt="$1"
  read -rp "$(echo -e "${YELLOW}[?]${NC} $prompt [S/n] ")" ans
  [[ -z "$ans" || "$ans" =~ ^[sSyY]$ ]]
}

wait_for() {
  local name="$1" url="$2" max="${3:-90}" i=0
  printf "  Aguardando %s" "$name"
  until curl -sf "$url" > /dev/null 2>&1; do
    printf "."
    sleep 3
    i=$((i + 3))
    [[ $i -ge $max ]] && { echo " timeout"; return 1; }
  done
  echo " OK"
}

read_xml_key() {
  python3 -c "
import xml.etree.ElementTree as ET
print(ET.parse('$1').getroot().find('ApiKey').text)
" 2>/dev/null
}

wait_for_xml_key() {
  local file="$1" max="${2:-120}" elapsed=0
  printf "  Aguardando config de %s" "$(basename "$(dirname "$file")")"
  until [[ -f "$file" ]] && grep -q "<ApiKey>" "$file" 2>/dev/null; do
    printf "."; sleep 3; elapsed=$((elapsed + 3))
    [[ $elapsed -ge $max ]] && { echo " timeout"; return 1; }
  done
  echo " OK"
}

load_env() { set -a; source .env; set +a; }

# ─── FASE 1 — VARIÁVEIS DE AMBIENTE ──────────────────────────────────────────

step "1/8 · Variáveis de ambiente"

if [[ ! -f .env ]]; then
  info "Criando .env a partir de .env.example..."
  cp .env.example .env

  # Detecta UID/GID automaticamente
  sed -i "s/^PUID=.*/PUID=$(id -u)/" .env
  sed -i "s/^PGID=.*/PGID=$(id -g)/" .env

  # Solicita valores obrigatórios interativamente
  echo ""
  echo "  Preencha os valores obrigatórios:"

  read -rp "  IP do servidor na LAN [192.168.0.11]: " SERVER_IP_INPUT
  SERVER_IP_INPUT="${SERVER_IP_INPUT:-192.168.0.11}"
  sed -i "s/^SERVER_IP=.*/SERVER_IP=$SERVER_IP_INPUT/" .env

  read -rp "  Domínio público (ex: meudominio.com.br): " DOMAIN_INPUT
  sed -i "s/^DOMAIN=.*/DOMAIN=$DOMAIN_INPUT/" .env

  read -rsp "  Senha do Pi-hole: " PH_PASS; echo
  sed -i "s/^PIHOLE_PASSWORD=.*/PIHOLE_PASSWORD=$PH_PASS/" .env

  read -rsp "  Senha MySQL root (Nextcloud): " MR_PASS; echo
  sed -i "s/^MYSQL_ROOT_PASSWORD=.*/MYSQL_ROOT_PASSWORD=$MR_PASS/" .env

  read -rsp "  Senha MySQL usuario nextcloud: " MU_PASS; echo
  sed -i "s/^MYSQL_PASSWORD=.*/MYSQL_PASSWORD=$MU_PASS/" .env

  read -rsp "  Senha admin Nextcloud: " NC_PASS; echo
  sed -i "s/^NEXTCLOUD_ADMIN_PASSWORD=.*/NEXTCLOUD_ADMIN_PASSWORD=$NC_PASS/" .env

  read -rp "  Usuário OpenSubtitles.com (deixe vazio para pular): " OS_USER
  read -rsp "  Senha OpenSubtitles.com: " OS_PASS; echo
  sed -i "s/^OPENSUBTITLES_USER=.*/OPENSUBTITLES_USER=$OS_USER/" .env
  sed -i "s/^OPENSUBTITLES_PASS=.*/OPENSUBTITLES_PASS=$OS_PASS/" .env
fi

load_env
log ".env carregado (SERVER_IP=${SERVER_IP}, DOMAIN=${DOMAIN})"

# ─── FASE 2 — SISTEMA ────────────────────────────────────────────────────────

step "2/8 · Preparação do sistema"

# Desativa DNSStubListener do systemd-resolved para liberar porta 53 para o Pi-hole
if systemctl is-active --quiet systemd-resolved; then
  if ! grep -q "DNSStubListener=no" /etc/systemd/resolved.conf 2>/dev/null; then
    info "Desativando DNSStubListener (libera porta 53 para Pi-hole)..."
    echo -e "\n[Resolve]\nDNSStubListener=no" | sudo tee -a /etc/systemd/resolved.conf > /dev/null
    sudo systemctl restart systemd-resolved
    sudo ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
    log "Porta 53 liberada"
  else
    log "Porta 53 já estava liberada"
  fi
fi

# ─── FASE 3 — CERTIFICADO SSL (nginx-proxy) ──────────────────────────────────

step "3/8 · Certificado SSL para acesso HTTPS local"

SSL_DIR="./config/nginx-proxy/ssl"
mkdir -p "$SSL_DIR" ./config/nginx-proxy/conf.d

if [[ ! -f "$SSL_DIR/cert.pem" ]]; then
  info "Gerando certificado autoassinado para ${SERVER_IP}..."

  cat > "$SSL_DIR/openssl.cnf" <<CNFEOF
[req]
default_bits       = 2048
prompt             = no
default_md         = sha256
distinguished_name = dn
x509_extensions    = v3_req

[dn]
CN = ${SERVER_IP}
O  = Homelab
C  = BR

[v3_req]
subjectAltName = @alt_names
keyUsage = critical, digitalSignature, keyEncipherment, keyCertSign, cRLSign
extendedKeyUsage = serverAuth
basicConstraints = critical, CA:TRUE

[alt_names]
IP.1 = ${SERVER_IP}
DNS.1 = localhost
CNFEOF

  openssl req -x509 -nodes -days 3650 -newkey rsa:2048 \
    -keyout "$SSL_DIR/key.pem" \
    -out    "$SSL_DIR/cert.pem" \
    -config "$SSL_DIR/openssl.cnf" 2>/dev/null
  log "Certificado gerado (válido 10 anos)"
else
  log "Certificado SSL já existe — pulando"
fi

# ─── FASE 4 — ESTRUTURA DE PASTAS ────────────────────────────────────────────

step "4/8 · Estrutura de pastas"

mkdir -p \
  config/{prowlarr,radarr,sonarr,lidarr,qbittorrent,jellyfin/cache} \
  config/{bazarr,plex,nextcloud,nginx-proxy/{conf.d,ssl}} \
  config/{pihole/etc-pihole,pihole/etc-dnsmasq.d} \
  config/homarr/{configs,icons,data} \
  media/{filmes,series,musicas} \
  downloads

log "Pastas criadas"

# ─── FASE 5 — CONTAINERS ─────────────────────────────────────────────────────

step "5/8 · Subindo containers"

docker compose up -d
log "Containers iniciados"

# ─── FASE 6 — PROVISIONAMENTO AUTOMÁTICO ─────────────────────────────────────

step "6/8 · Provisionamento automático"

# — Radarr —
info "Provisionando Radarr..."
wait_for_xml_key "./config/radarr/config.xml" && {
  wait_for "Radarr API" "http://localhost:7878/ping"
  RADARR_KEY=$(read_xml_key "./config/radarr/config.xml")
  [[ -n "$RADARR_KEY" ]] && python3 - "http://localhost:7878/api/v3" "$RADARR_KEY" <<'PYEOF'
import sys, json, urllib.request as req
base, key = sys.argv[1], sys.argv[2]
headers = {"X-Api-Key": key, "Content-Type": "application/json"}

# Limite de qualidade 85 MB/min (~10 GB/120min)
r = req.Request(f"{base}/qualitydefinition", headers=headers)
with req.urlopen(r) as resp: defs = json.loads(resp.read())
for d in defs:
    if (d.get("maxSize") or 0) == 0 or (d.get("maxSize") or 999) > 85:
        d["maxSize"] = 85.0; d["preferredSize"] = 80.0
        payload = json.dumps(d).encode()
        req.urlopen(req.Request(f"{base}/qualitydefinition/{d['id']}", data=payload, headers=headers, method="PUT")).read()
print("  Radarr: qualidades configuradas (85 MB/min)")

# Root folder /movies
with req.urlopen(req.Request(f"{base}/rootfolder", headers=headers)) as r: rfs = json.loads(r.read())
if not any(rf["path"] == "/movies" for rf in rfs):
    req.urlopen(req.Request(f"{base}/rootfolder", data=json.dumps({"path":"/movies"}).encode(), headers=headers, method="POST")).read()
    print("  Radarr: root folder /movies adicionado")

# Lista Letterboxd
lb_url = "https://letterboxd-list-radarr.onrender.com/rednev/list/red-list/"
with req.urlopen(req.Request(f"{base}/importlist", headers=headers)) as r: lists = json.loads(r.read())
if not any(lb_url in str(l) for l in lists):
    with req.urlopen(req.Request(f"{base}/qualityprofile", headers=headers)) as r: profiles = json.loads(r.read())
    pid = profiles[0]["id"] if profiles else 1
    payload = {"enabled":True,"enableAuto":True,"searchOnAdd":True,"monitor":"movieOnly",
               "minimumAvailability":"announced","rootFolderPath":"/movies","qualityProfileId":pid,
               "listType":"advanced","listOrder":6,"name":"Letterboxd — Red List",
               "fields":[{"order":0,"name":"url","value":lb_url}],
               "implementationName":"Custom Lists","implementation":"RadarrListImport",
               "configContract":"RadarrListSettings","infoLink":"","tags":[]}
    req.urlopen(req.Request(f"{base}/importlist", data=json.dumps(payload).encode(), headers=headers, method="POST")).read()
    print("  Radarr: lista Letterboxd adicionada")
PYEOF
} || warn "Radarr: provisionamento pulado"

# — Sonarr —
info "Provisionando Sonarr..."
wait_for_xml_key "./config/sonarr/config.xml" && {
  wait_for "Sonarr API" "http://localhost:8989/ping"
  SONARR_KEY=$(read_xml_key "./config/sonarr/config.xml")
  [[ -n "$SONARR_KEY" ]] && python3 - "http://localhost:8989/api/v3" "$SONARR_KEY" <<'PYEOF'
import sys, json, urllib.request as req
base, key = sys.argv[1], sys.argv[2]
headers = {"X-Api-Key": key, "Content-Type": "application/json"}
r = req.Request(f"{base}/qualitydefinition", headers=headers)
with req.urlopen(r) as resp: defs = json.loads(resp.read())
for d in defs:
    if (d.get("maxSize") or 0) == 0 or (d.get("maxSize") or 999) > 85:
        d["maxSize"] = 85.0; d["preferredSize"] = 80.0
        req.urlopen(req.Request(f"{base}/qualitydefinition/{d['id']}", data=json.dumps(d).encode(), headers=headers, method="PUT")).read()
print("  Sonarr: qualidades configuradas (85 MB/min)")
PYEOF
} || warn "Sonarr: provisionamento pulado"

# — Pi-hole —
info "Configurando Pi-hole..."
wait_for "Pi-hole" "http://localhost:8053/admin" 60 && {
  docker exec pihole pihole setpassword "${PIHOLE_PASSWORD}" > /dev/null 2>&1
  log "Pi-hole: senha configurada"
} || warn "Pi-hole: não respondeu, configure a senha manualmente em http://${SERVER_IP}:8053/admin"

# — Bazarr — provedores e credenciais
info "Configurando Bazarr..."
wait_for "Bazarr" "http://localhost:6767" 90 && {
  sleep 5  # aguarda Bazarr escrever o config inicial
  BAZARR_CFG="./config/bazarr/config/config.yaml"
  if [[ -f "$BAZARR_CFG" ]]; then
    # Atualiza provedores habilitados
    sed -i '/^  enabled_providers:/,/^  [^ ]/{/^  - /d}' "$BAZARR_CFG"
    sed -i "s/^  enabled_providers:.*/  enabled_providers:\n  - opensubtitlescom\n  - subf2m/" "$BAZARR_CFG"
    sed -i "s/^  single_language:.*/  single_language: false/" "$BAZARR_CFG"

    # Credenciais opensubtitlescom
    if [[ -n "${OPENSUBTITLES_USER:-}" ]]; then
      python3 - "$BAZARR_CFG" "$OPENSUBTITLES_USER" "$OPENSUBTITLES_PASS" <<'PYEOF'
import sys
cfg, user, passwd = sys.argv[1], sys.argv[2], sys.argv[3]
with open(cfg) as f: content = f.read()
import re
content = re.sub(r'(opensubtitlescom:\n(?:.*\n)*?  username: ).*', rf'\g<1>{user}', content)
content = re.sub(r'(opensubtitlescom:\n(?:.*\n)*?  password: ).*', rf'\g<1>{passwd}', content)
with open(cfg, 'w') as f: f.write(content)
print("  Bazarr: credenciais opensubtitlescom configuradas")
PYEOF
    fi

    docker compose restart bazarr > /dev/null 2>&1
    log "Bazarr: provedores configurados"
  fi

  # Instala ffsubsync para sincronização de legendas
  info "Instalando ffsubsync no Bazarr..."
  docker exec bazarr pip3 install -q ffsubsync 2>/dev/null && log "ffsubsync instalado" || warn "ffsubsync: falha na instalação"
} || warn "Bazarr: provisionamento pulado"

# ─── FASE 7 — PLEX (requer interação) ────────────────────────────────────────

step "7/8 · Plex — vínculo com a conta"

PLEX_PREFS="./config/plex/Library/Application Support/Plex Media Server/Preferences.xml"

if [[ -f "$PLEX_PREFS" ]] && grep -q "PlexOnlineToken" "$PLEX_PREFS" 2>/dev/null; then
  log "Plex já está vinculado — pulando"
else
  echo ""
  echo "  O Plex precisa ser vinculado à sua conta uma única vez."
  echo "  Você precisará de um token que expira em 4 minutos."
  echo ""
  echo -e "  ${YELLOW}1.${NC} Abra em outro dispositivo: ${BLUE}https://www.plex.tv/claim${NC}"
  echo -e "  ${YELLOW}2.${NC} Faça login com sua conta Google"
  echo -e "  ${YELLOW}3.${NC} Copie o token (começa com 'claim-...')"
  echo ""
  read -rp "  Cole o token aqui: " PLEX_TOKEN_INPUT

  if [[ -n "$PLEX_TOKEN_INPUT" ]]; then
    sed -i "s/^PLEX_CLAIM=.*/PLEX_CLAIM=$PLEX_TOKEN_INPUT/" .env

    # Para o Plex, sobrescreve Preferences.xml com customConnections e reinicia
    docker compose stop plex > /dev/null 2>&1

    mkdir -p "$(dirname "$PLEX_PREFS")"
    cat > "$PLEX_PREFS" <<PLEXEOF
<?xml version="1.0" encoding="utf-8"?>
<Preferences TranscoderTempDirectory="/transcode" customConnections="https://plex.${DOMAIN}" allowedNetworks="192.168.0.0/24,172.16.0.0/12,127.0.0.1"/>
PLEXEOF

    docker compose up -d plex > /dev/null 2>&1

    info "Aguardando Plex processar o token (pode levar ~20s)..."
    sleep 20
    if grep -q "PlexOnlineToken" "$PLEX_PREFS" 2>/dev/null; then
      log "Plex vinculado com sucesso"
      sed -i "s/^PLEX_CLAIM=.*/PLEX_CLAIM=/" .env
    else
      warn "Plex: token pode ter expirado. Rode novamente esta seção ou acesse http://${SERVER_IP}:32400/web para configurar manualmente."
    fi
  else
    warn "Plex: token não informado. Acesse http://${SERVER_IP}:32400/web e faça login manualmente."
  fi
fi

# ─── FASE 8 — CLOUDFLARE TUNNEL (requer interação) ───────────────────────────

step "8/8 · Cloudflare Tunnel — acesso pela internet"

load_env

if [[ -n "${CLOUDFLARE_TUNNEL_ID:-}" ]] && systemctl is-active --quiet cloudflared 2>/dev/null; then
  log "Cloudflare Tunnel já configurado e ativo — pulando"
else
  if ask_yes "Configurar acesso pela internet via Cloudflare Tunnel?"; then

    # Instala cloudflared se necessário
    if ! command -v cloudflared &>/dev/null; then
      info "Instalando cloudflared..."
      curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb \
        -o /tmp/cloudflared.deb
      sudo dpkg -i /tmp/cloudflared.deb > /dev/null 2>&1
      log "cloudflared instalado"
    fi

    # Autenticação interativa
    echo ""
    echo -e "  ${YELLOW}PASSO 1/3 — Autenticar no Cloudflare${NC}"
    echo "  O comando abaixo vai abrir um link no terminal."
    echo "  Abra o link no navegador, selecione seu domínio e autorize."
    echo ""
    pause "Pronto para iniciar a autenticação?"
    cloudflared tunnel login

    # Cria o tunnel
    echo ""
    echo -e "  ${YELLOW}PASSO 2/3 — Criar tunnel${NC}"
    read -rp "  Nome do tunnel [media-server]: " TUNNEL_NAME
    TUNNEL_NAME="${TUNNEL_NAME:-media-server}"

    TUNNEL_CREATE_OUTPUT=$(cloudflared tunnel create "$TUNNEL_NAME" 2>&1)
    echo "$TUNNEL_CREATE_OUTPUT"
    TUNNEL_ID=$(echo "$TUNNEL_CREATE_OUTPUT" | grep -oP '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}' | head -1)

    if [[ -z "$TUNNEL_ID" ]]; then
      warn "Não foi possível detectar o Tunnel ID automaticamente."
      read -rp "  Cole o Tunnel ID manualmente: " TUNNEL_ID
    fi

    sed -i "s/^CLOUDFLARE_TUNNEL_ID=.*/CLOUDFLARE_TUNNEL_ID=$TUNNEL_ID/" .env
    load_env

    # Gera config do cloudflared
    echo ""
    echo -e "  ${YELLOW}PASSO 3/3 — Configurar rotas DNS${NC}"

    CREDS_FILE="$HOME/.cloudflared/${TUNNEL_ID}.json"
    sudo tee /etc/cloudflared/config.yml > /dev/null <<CFEOF
tunnel: ${TUNNEL_ID}
credentials-file: ${CREDS_FILE}

ingress:
  - hostname: home.${DOMAIN}
    service: http://localhost:7575
  - hostname: nextcloud.${DOMAIN}
    service: http://localhost:8181
  - hostname: jellyfin.${DOMAIN}
    service: http://localhost:8096
  - hostname: plex.${DOMAIN}
    service: http://localhost:32400
  - service: http_status:404
CFEOF

    # Cria registros DNS
    for subdomain in home nextcloud jellyfin plex; do
      cloudflared tunnel route dns "$TUNNEL_ID" "${subdomain}.${DOMAIN}" 2>/dev/null && \
        log "DNS criado: ${subdomain}.${DOMAIN}" || \
        warn "DNS ${subdomain}.${DOMAIN}: já existe ou erro — verifique no painel Cloudflare"
    done

    # Instala e ativa o serviço
    sudo cloudflared service install 2>/dev/null || true
    sudo systemctl enable --now cloudflared
    log "Cloudflare Tunnel ativo"
  fi
fi

# ─── TAILSCALE (opcional) ─────────────────────────────────────────────────────

echo ""
if ask_yes "Instalar Tailscale? (VPN para acesso remoto + Pi-hole em todos os dispositivos)"; then
  if ! command -v tailscale &>/dev/null; then
    info "Instalando Tailscale..."
    curl -fsSL https://tailscale.com/install.sh -o /tmp/tailscale-install.sh
    sudo bash /tmp/tailscale-install.sh > /dev/null 2>&1
    log "Tailscale instalado"
  fi

  echo ""
  echo "  O comando abaixo vai gerar um link de autenticação."
  echo "  Abra o link no navegador e faça login com sua conta."
  echo ""
  pause "Pronto para autenticar o Tailscale?"
  sudo tailscale up --advertise-routes="${SERVER_IP%.*}.0/24" --ssh --accept-dns=false

  echo ""
  echo -e "  ${YELLOW}Após autenticar, no painel Tailscale (https://login.tailscale.com/admin):${NC}"
  echo "  - DNS → Nameservers → Add nameserver (Custom): IP Tailscale deste servidor,"
  echo "    com 'Restrict to domain' = lab  → faz os nomes *.lab funcionarem pela VPN."
  echo "  - (Opcional) Machines → este nó → Edit route settings → aprovar a subnet"
  echo "    route, só se quiser alcançar OUTROS aparelhos da LAN pela VPN."
fi

# ─── RESUMO FINAL ─────────────────────────────────────────────────────────────

load_env

echo ""
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}  Stack no ar!${NC}"
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo "  INTERNET (Cloudflare Tunnel):"
echo "    Dashboard   → https://home.${DOMAIN}"
echo "    Jellyfin    → https://jellyfin.${DOMAIN}"
echo "    Plex        → https://plex.${DOMAIN}"
echo "    Nextcloud   → https://nextcloud.${DOMAIN}"
echo ""
echo "  LAN (${SERVER_IP}):"
echo "    Dashboard   → http://${SERVER_IP}:7575  (Homarr)"
echo "    Jellyfin    → http://${SERVER_IP}:8096"
echo "    Plex        → http://${SERVER_IP}:32400/web"
echo "    Nextcloud   → http://${SERVER_IP}:8181"
echo "    Radarr      → http://${SERVER_IP}:7878"
echo "    Sonarr      → http://${SERVER_IP}:8989"
echo "    Prowlarr    → http://${SERVER_IP}:9696"
echo "    Bazarr      → http://${SERVER_IP}:6767"
echo "    qBittorrent → http://${SERVER_IP}:8080"
echo "    Pi-hole     → http://${SERVER_IP}:8053/admin"
echo ""
echo -e "  ${YELLOW}Passos manuais restantes:${NC}"
echo "    1. Prowlarr  → Settings → Apps → adicionar Radarr, Sonarr e Lidarr"
echo "    2. Prowlarr  → Indexers → adicionar indexadores"
echo "    3. qBittorrent → Preferences → Web UI → definir usuário/senha"
echo "    4. Homarr      → abrir http://${SERVER_IP}:7575 e adicionar os serviços no dashboard"
echo "    5. Jellyfin  → Settings → Playback → Transcoding → ativar VA-API"
if command -v tailscale &>/dev/null; then
  echo "    6. Tailscale → painel web → DNS split (domínio lab) p/ os nomes .lab"
fi
echo ""
