#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "→ Subindo serviços Docker..."
docker compose -f "$SCRIPT_DIR/docker-compose.yml" up -d

echo "→ Iniciando bot Telegram..."
if systemctl --user is-enabled telegram-bot &>/dev/null; then
    systemctl --user start telegram-bot
    echo "  bot: $(systemctl --user is-active telegram-bot)"
else
    echo "  bot não instalado — rode primeiro: bash $SCRIPT_DIR/bot/install-host.sh"
fi

echo "✓ Pronto!"
