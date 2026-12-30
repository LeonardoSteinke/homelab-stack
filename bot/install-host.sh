#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "=== [1/3] ffmpeg ==="
if ! command -v ffmpeg &>/dev/null; then
    sudo apt-get install -y ffmpeg
else
    echo "  já instalado"
fi

echo "=== [2/3] Ambiente Python ==="
sudo apt-get install -y python3-venv
python3 -m venv "$SCRIPT_DIR/venv"
"$SCRIPT_DIR/venv/bin/pip" install --upgrade pip -q
"$SCRIPT_DIR/venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt" -q
echo "  venv criado em $SCRIPT_DIR/venv"

echo "=== [3/3] Serviço systemd ==="
mkdir -p ~/.config/systemd/user

cat > ~/.config/systemd/user/telegram-bot.service << EOF
[Unit]
Description=Telegram Homelab Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${SCRIPT_DIR}
EnvironmentFile=${PROJECT_DIR}/.env
Environment=WORKSPACE=${PROJECT_DIR}
ExecStart=${SCRIPT_DIR}/venv/bin/python bot.py
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable telegram-bot
loginctl enable-linger "$USER" 2>/dev/null || sudo loginctl enable-linger "$USER"

echo ""
echo "✓ Instalação concluída!"
echo ""
echo "  Subir tudo:      bash ${PROJECT_DIR}/start.sh"
echo "  Só o bot:        systemctl --user start telegram-bot"
echo "  Logs do bot:     journalctl --user -fu telegram-bot"
echo "  Status do bot:   systemctl --user status telegram-bot"
