#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "=== [1/5] Node.js 20 ==="
if ! command -v node &>/dev/null; then
    curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
    sudo apt-get install -y nodejs
else
    echo "  já instalado: $(node --version)"
fi

echo "=== [2/5] ffmpeg ==="
if ! command -v ffmpeg &>/dev/null; then
    sudo apt-get install -y ffmpeg
else
    echo "  já instalado"
fi

echo "=== [3/5] Claude Code CLI ==="
if ! command -v claude &>/dev/null; then
    sudo npm install -g @anthropic-ai/claude-code
else
    echo "  já instalado: $(claude --version 2>/dev/null || echo 'ok')"
fi

echo "=== [4/5] Ambiente Python ==="
sudo apt-get install -y python3-venv
python3 -m venv "$SCRIPT_DIR/venv"
"$SCRIPT_DIR/venv/bin/pip" install --upgrade pip -q
"$SCRIPT_DIR/venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt" -q
# Libs CUDA para o Whisper rodar na GPU (NVIDIA). Inócuas sem driver.
"$SCRIPT_DIR/venv/bin/pip" install nvidia-cublas-cu12 nvidia-cudnn-cu12 -q
echo "  venv criado em $SCRIPT_DIR/venv"

echo "=== [5/5] Serviço systemd ==="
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
Environment=OLLAMA_URL=http://localhost:11434
Environment=WORKSPACE=${PROJECT_DIR}
Environment=LD_LIBRARY_PATH=${SCRIPT_DIR}/venv/lib/python3.12/site-packages/nvidia/cublas/lib:${SCRIPT_DIR}/venv/lib/python3.12/site-packages/nvidia/cudnn/lib:${SCRIPT_DIR}/venv/lib/python3.12/site-packages/nvidia/cuda_nvrtc/lib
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
loginctl enable-linger "$USER"

echo ""
echo "✓ Instalação concluída!"
echo ""
echo "  Subir tudo:      bash ${PROJECT_DIR}/start.sh"
echo "  Só o bot:        systemctl --user start telegram-bot"
echo "  Logs do bot:     journalctl --user -fu telegram-bot"
echo "  Status do bot:   systemctl --user status telegram-bot"
