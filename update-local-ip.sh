#!/bin/bash
# update-local-ip.sh — Detecta o IP LAN atual e atualiza LOCAL_IP no .env.
# Reinicia jellyfin, nextcloud e nginx-proxy apenas se o IP mudou.
#
# Uso:
#   ./update-local-ip.sh          # detecta e aplica se necessário
#   ./update-local-ip.sh --check  # só verifica, sem aplicar
#
# Instalação automática: ver comentário ao final do arquivo.

set -euo pipefail

WORKSPACE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$WORKSPACE/.env"
LOG_TAG="update-local-ip"

log()  { echo "$(date '+%H:%M:%S') $*" | tee -a /tmp/update-local-ip.log; }
ok()   { log "✅ $*"; }
warn() { log "⚠️  $*"; }
err()  { log "❌ $*" >&2; }

# ─── --install: cria serviço systemd + dispatcher NM ─────────────────────────

if [[ "${1:-}" == "--install" ]]; then
    SCRIPT_PATH="$(realpath "${BASH_SOURCE[0]}")"
    SERVICE_DIR="$HOME/.config/systemd/user"
    SERVICE_FILE="$SERVICE_DIR/media-local-ip.service"
    DISPATCHER="/etc/NetworkManager/dispatcher.d/99-media-server"

    # Serviço systemd user (roda no boot após rede subir)
    mkdir -p "$SERVICE_DIR"
    cat > "$SERVICE_FILE" << EOF
[Unit]
Description=Atualiza LOCAL_IP do media server após rede subir
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStartPre=/bin/sleep 3
ExecStart=$SCRIPT_PATH
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable media-local-ip.service
    ok "Serviço systemd instalado e habilitado: media-local-ip.service"

    # Dispatcher NetworkManager (dispara ao plugar/desplugar cabo ou reconectar WiFi)
    sudo tee "$DISPATCHER" > /dev/null << DISPATCHER_EOF
#!/bin/bash
# Atualiza LOCAL_IP quando enp2s0 ou wlp3s0 mudam de estado.
IFACE="\$1"
EVENT="\$2"
[[ "\$EVENT" != "up" ]] && exit 0
[[ "\$IFACE" == "enp2s0" || "\$IFACE" == "wlp3s0" ]] || exit 0
sleep 2
runuser -l $(whoami) -c "systemctl --user start media-local-ip.service"
DISPATCHER_EOF
    sudo chmod +x "$DISPATCHER"
    ok "Dispatcher NetworkManager instalado: $DISPATCHER"

    echo
    echo "Instalação concluída."
    echo "  • No boot: systemctl --user start media-local-ip  (automático)"
    echo "  • Manual:  ./update-local-ip.sh"
    echo "  • Status:  systemctl --user status media-local-ip"
    echo "  • Logs:    journalctl --user -u media-local-ip -f"
    exit 0
fi

# ─── Detecção de IP ───────────────────────────────────────────────────────────

detect_lan_ip() {
    local iface ip

    # Método primário: interface usada pela rota default (o que o kernel escolhe)
    iface=$(ip route show default 2>/dev/null | awk 'NR==1 {print $5}')
    if [[ -n "$iface" ]]; then
        ip=$(ip addr show "$iface" 2>/dev/null \
             | awk '/inet / {split($2,a,"/"); print a[1]; exit}')
        if [[ -n "$ip" ]]; then
            log "Interface ativa: $iface ($ip)" >&2
            echo "$ip"
            return 0
        fi
    fi

    # Fallback: ethernet primeiro, depois WiFi
    for iface in enp2s0 eth0 wlp3s0 wlan0; do
        ip=$(ip addr show "$iface" 2>/dev/null \
             | awk '/inet / {split($2,a,"/"); print a[1]; exit}')
        if [[ -n "$ip" ]]; then
            log "Fallback para $iface ($ip)" >&2
            echo "$ip"
            return 0
        fi
    done

    return 1
}

# ─── Main ─────────────────────────────────────────────────────────────────────

log "Verificando LOCAL_IP..."

if ! CURRENT_IP=$(detect_lan_ip); then
    err "Não foi possível detectar o IP da LAN."
    exit 1
fi

STORED_IP=$(grep '^LOCAL_IP=' "$ENV_FILE" 2>/dev/null | cut -d= -f2 || true)

log "Detectado: $CURRENT_IP  |  .env atual: ${STORED_IP:-<vazio>}"

if [[ "${1:-}" == "--check" ]]; then
    if [[ "$CURRENT_IP" == "$STORED_IP" ]]; then
        ok "IP sem mudança ($CURRENT_IP)."
    else
        warn "IP diferente. Rode sem --check para aplicar."
    fi
    exit 0
fi

if [[ "$CURRENT_IP" == "$STORED_IP" ]]; then
    ok "LOCAL_IP sem mudança ($CURRENT_IP). Verificando containers..."
    # Garante que os containers estejam rodando e nas redes corretas após reboot.
    # --force-recreate corrige caso o Docker tenha os preso na rede errada.
    docker compose -f "$WORKSPACE/docker-compose.yml" up -d --force-recreate \
        jellyfin nextcloud nginx-proxy 2>&1 | tee -a /tmp/update-local-ip.log
    ok "Containers verificados."
    exit 0
fi

# ─── Atualiza .env ────────────────────────────────────────────────────────────

if grep -q '^LOCAL_IP=' "$ENV_FILE" 2>/dev/null; then
    sed -i "s/^LOCAL_IP=.*/LOCAL_IP=$CURRENT_IP/" "$ENV_FILE"
else
    printf '\nLOCAL_IP=%s\n' "$CURRENT_IP" >> "$ENV_FILE"
fi

ok "LOCAL_IP atualizado: ${STORED_IP:-?} → $CURRENT_IP"

# ─── Reinicia containers afetados ────────────────────────────────────────────

log "Reiniciando containers (jellyfin, nextcloud, nginx-proxy)..."
docker compose -f "$WORKSPACE/docker-compose.yml" up -d --force-recreate \
    jellyfin nextcloud nginx-proxy 2>&1 | tee -a /tmp/update-local-ip.log

ok "Pronto. Jellyfin/Nextcloud agora escutam em $CURRENT_IP e ${TAILSCALE_IP:-100.64.0.10}."

