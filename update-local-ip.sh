#!/usr/bin/env bash
# Mantém LOCAL_IP/SERVER_IP do .env e o DNS LAN (Pi-hole) alinhados à rota Ethernet/Wi-Fi atual.
# Os serviços usam bindings IPv4 genéricos; não é preciso recriar a stack inteira.
set -euo pipefail

WORKSPACE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$WORKSPACE/.env"
DNS_FILE="$WORKSPACE/config/pihole/etc-dnsmasq.d/99-runtime-lan.conf"
STATE_DIR="$HOME/.local/state/media-local-ip"
APPLIED_IP_FILE="$STATE_DIR/applied-ip"
UNIT_DIR="$HOME/.config/systemd/user"

install_timer() {
    mkdir -p "$UNIT_DIR"
    cat > "$UNIT_DIR/media-local-ip.service" <<UNIT
[Unit]
Description=Atualiza IP LAN e DNS do homelab
After=network-online.target docker.service

[Service]
Type=oneshot
WorkingDirectory=$WORKSPACE
ExecStart=$WORKSPACE/update-local-ip.sh --apply
UNIT
    cat > "$UNIT_DIR/media-local-ip.timer" <<'UNIT'
[Unit]
Description=Verifica mudanças de IP LAN do homelab

[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
AccuracySec=5s
Persistent=true
Unit=media-local-ip.service

[Install]
WantedBy=timers.target
UNIT
    loginctl enable-linger "$USER" 2>/dev/null || sudo loginctl enable-linger "$USER"
    systemctl --user daemon-reload
    systemctl --user enable --now media-local-ip.timer
    echo "Timer media-local-ip.timer instalado e ativo (verificação a cada 30s)."
}

case "${1:---apply}" in
    --install)
        install_timer
        ;;
    --apply|--check)
        [[ -f "$ENV_FILE" ]] || { echo "Arquivo .env não encontrado: $ENV_FILE" >&2; exit 1; }
        CURRENT_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "src" && !v) v=$(i+1)} END {print v}')"
        if [[ ! "$CURRENT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
            echo "Não consegui detectar um IP IPv4 na rota padrão; vou tentar novamente depois."
            exit 1
        fi
        STORED_IP="$(awk -F= '$1 == "LOCAL_IP" {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE")"
        STORED_SERVER_IP="$(awk -F= '$1 == "SERVER_IP" {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE")"
        APPLIED_IP="$(cat "$APPLIED_IP_FILE" 2>/dev/null || true)"
        # Nomes que apontam para esta máquina na rede: .lab (quando não há Tailscale) e LAN_DOMAINS.
        # LAN_DOMAINS_PUBLIC são subdomínios que continuam no DNS público.
        ler() { awk -F= -v k="$1" '$1 == k {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE"; }
        DNS_RULES=""
        [[ -n "$(ler TAILSCALE_IP)" ]] || DNS_RULES+="address=/lab/$CURRENT_IP"$'\n'
        DOMAINS="$(ler LAN_DOMAINS)"; PUBLIC="$(ler LAN_DOMAINS_PUBLIC)"
        for name in ${DOMAINS//,/ }; do DNS_RULES+="address=/$name/$CURRENT_IP"$'\n'; done
        for name in ${PUBLIC//,/ }; do DNS_RULES+="server=/$name/#"$'\n'; done
        HAS_PIHOLE=0
        if docker container inspect pihole >/dev/null 2>&1; then HAS_PIHOLE=1; fi
        DNS_CHANGED=0
        if [[ "$HAS_PIHOLE" == 1 && "$(cat "$DNS_FILE" 2>/dev/null)" != "${DNS_RULES%$'\n'}" ]]; then
            DNS_CHANGED=1
        fi
        ENV_CHANGED=0
        if [[ "$CURRENT_IP" != "$STORED_IP" || "$CURRENT_IP" != "$STORED_SERVER_IP" ]]; then
            ENV_CHANGED=1
        fi
        RECONCILE=0
        if [[ "$CURRENT_IP" != "$APPLIED_IP" ]]; then
            RECONCILE=1
        fi
        if [[ "$1" == "--check" ]]; then
            if [[ "$ENV_CHANGED" == 0 && "$DNS_CHANGED" == 0 && "$RECONCILE" == 0 ]]; then
                echo "IP LAN e DNS já estão atualizados ($CURRENT_IP)."
            else
                echo "IP da rota: $CURRENT_IP; .env: $ENV_CHANGED; DNS: $DNS_CHANGED; containers: $RECONCILE."
            fi
            exit 0
        fi
        if [[ "$ENV_CHANGED" == 0 && "$DNS_CHANGED" == 0 && "$RECONCILE" == 0 ]]; then
            exit 0
        fi
        if [[ "$DNS_CHANGED" == 1 ]]; then
            printf '%s' "$DNS_RULES" > "$DNS_FILE"
        fi
        python3 - "$ENV_FILE" "$CURRENT_IP" <<'PYTHON_ENV'
import os, stat, sys, tempfile
path, address = sys.argv[1:]
with open(path, encoding="utf-8") as stream:
    lines = stream.readlines()
values = {"LOCAL_IP": address, "SERVER_IP": address}
seen, updated = set(), []
for line in lines:
    key = line.split("=", 1)[0] if "=" in line and not line.lstrip().startswith("#") else None
    if key in values:
        updated.append(f"{key}={values[key]}\n")
        seen.add(key)
    else:
        updated.append(line)
for key, value in values.items():
    if key not in seen:
        updated.append(f"{key}={value}\n")
mode = stat.S_IMODE(os.stat(path).st_mode)
fd, temporary = tempfile.mkstemp(prefix=".env.", dir=os.path.dirname(path), text=True)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.writelines(updated)
    os.chmod(temporary, mode)
    os.replace(temporary, path)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
PYTHON_ENV
        if [[ "$HAS_PIHOLE" == 1 && ( "$DNS_CHANGED" == 1 || "$RECONCILE" == 1 ) ]]; then
            docker compose -f "$WORKSPACE/docker-compose.yml" up -d pihole
            docker compose -f "$WORKSPACE/docker-compose.yml" restart pihole
        fi
        if [[ "$RECONCILE" == 1 ]]; then
            mkdir -p "$STATE_DIR"
            printf '%s\n' "$CURRENT_IP" > "$APPLIED_IP_FILE"
        fi
        echo "IP LAN e DNS reconciliados para $CURRENT_IP."
        ;;
    *)
        echo "Uso: $0 [--install|--apply|--check]" >&2
        exit 2
        ;;
esac
