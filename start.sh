#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "→ Subindo serviços Docker..."
cd "$SCRIPT_DIR"
if grep -qE '^COMPOSE_PROFILES=.+' .env; then docker compose up -d; fi
for p in immich calibre; do   # fotos e livros: só se instalados
  if [[ -f "projects/$p/.env" ]]; then docker compose --project-directory "projects/$p" up -d; fi
done

echo "→ Iniciando bot Telegram..."
if systemctl --user is-enabled telegram-bot &>/dev/null; then
    systemctl --user start telegram-bot
    echo "  bot: $(systemctl --user is-active telegram-bot)"
else
    echo "  bot não instalado — rode primeiro: bash $SCRIPT_DIR/bot/install-host.sh"
fi

echo "✓ Pronto!"
