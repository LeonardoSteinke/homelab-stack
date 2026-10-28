#!/usr/bin/env bash
# Mantém Nextcloud e DNS local alinhados à rota Ethernet/Wi-Fi atual.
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
Description=Atualiza IP LAN confiável do Nextcloud e DNS do homelab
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
    loginctl enable-linger "$USER"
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
        CURRENT_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "src") {print $(i+1); exit}}')"
        if [[ ! "$CURRENT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
            echo "Não consegui detectar um IP IPv4 na rota padrão; vou tentar novamente depois."
            exit 1
        fi
        STORED_IP="$(awk -F= '$1 == "LOCAL_IP" {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE")"
        STORED_SERVER_IP="$(awk -F= '$1 == "SERVER_IP" {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE")"
        APPLIED_IP="$(cat "$APPLIED_IP_FILE" 2>/dev/null || true)"
        KAZARI_DNS_RULE='server=/kazari.seudominio.com.br/#'
        DNS_CHANGED=0
        if [[ ! -f "$DNS_FILE" ]] || ! grep -qxF "address=/seudominio.com.br/$CURRENT_IP" "$DNS_FILE" || ! grep -qxF "$KAZARI_DNS_RULE" "$DNS_FILE"; then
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
                echo "IP LAN, DNS e trusted domains já estão atualizados ($CURRENT_IP)."
            else
                echo "IP da rota: $CURRENT_IP; .env: $ENV_CHANGED; DNS: $DNS_CHANGED; containers: $RECONCILE."
            fi
            exit 0
        fi
        if [[ "$ENV_CHANGED" == 0 && "$DNS_CHANGED" == 0 && "$RECONCILE" == 0 ]]; then
            exit 0
        fi
        if [[ "$DNS_CHANGED" == 1 ]]; then
            printf 'address=/seudominio.com.br/%s\n%s\n' "$CURRENT_IP" "$KAZARI_DNS_RULE" > "$DNS_FILE"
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
        if [[ "$RECONCILE" == 1 ]]; then
            docker compose -f "$WORKSPACE/docker-compose.yml" up -d nextcloud
            CURRENT_DOMAIN="$(awk -F= '$1 == "DOMAIN" {print substr($0, index($0, "=") + 1); exit}' "$ENV_FILE")"
            python3 - "$WORKSPACE" "$CURRENT_IP" "$CURRENT_DOMAIN" <<'PYTHON_TRUST'
import ipaddress, json, subprocess, sys, time
workspace, current_ip, public_domain = sys.argv[1:]
def docker(*args):
    return subprocess.run(["docker", "compose", "-f", workspace + "/docker-compose.yml", *args],
                          cwd=workspace, text=True, capture_output=True, check=True)
for _ in range(20):
    status = docker("exec", "-T", "nextcloud", "php", "occ", "status")
    if status.returncode == 0:
        break
    time.sleep(2)
else:
    raise SystemExit("Nextcloud ainda não aceita comandos occ; nova tentativa no próximo ciclo.")
result = docker("exec", "-T", "nextcloud", "php", "occ", "config:system:get",
                "trusted_domains", "--output=json")
domains = json.loads(result.stdout)
def is_old_lan_ip(value):
    try:
        address = ipaddress.ip_address(value)
        return address.version == 4 and address.is_private
    except ValueError:
        return False
updated = [domain for domain in domains if not is_old_lan_ip(domain)]
if public_domain:
    nextcloud_domain = "nextcloud." + public_domain
    if nextcloud_domain not in updated:
        updated.append(nextcloud_domain)
if current_ip not in updated:
    updated.append(current_ip)
for index, domain in enumerate(updated):
    docker("exec", "-T", "nextcloud", "php", "occ", "config:system:set", "trusted_domains",
           str(index), "--value", domain)
for index in range(len(domains) - 1, len(updated) - 1, -1):
    docker("exec", "-T", "nextcloud", "php", "occ", "config:system:delete", "trusted_domains", str(index))
PYTHON_TRUST
        fi
        if [[ "$DNS_CHANGED" == 1 || "$RECONCILE" == 1 ]]; then
            docker compose -f "$WORKSPACE/docker-compose.yml" up -d pihole
            docker compose -f "$WORKSPACE/docker-compose.yml" restart pihole
        fi
        if [[ "$RECONCILE" == 1 ]]; then
            mkdir -p "$STATE_DIR"
            printf '%s\n' "$CURRENT_IP" > "$APPLIED_IP_FILE"
        fi
        echo "IP LAN, trusted domains e DNS reconciliados para $CURRENT_IP."
        ;;
    *)
        echo "Uso: $0 [--install|--apply|--check]" >&2
        exit 2
        ;;
esac
