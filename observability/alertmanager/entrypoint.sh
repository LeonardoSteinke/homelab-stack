#!/bin/sh
set -eu
umask 077
mkdir -p /run/alertmanager
if [ -z "${TELEGRAM_TOKEN:-}" ]; then
  echo "TELEGRAM_TOKEN não configurado" >&2
  exit 1
fi
chat_id="${TELEGRAM_USER_ID%%,*}"
if [ -z "$chat_id" ]; then
  echo "TELEGRAM_USER_ID não configurado" >&2
  exit 1
fi
printf '%s' "$TELEGRAM_TOKEN" > /run/alertmanager/telegram-token
printf '%s' "$chat_id" > /run/alertmanager/telegram-chat-id
exec /bin/alertmanager --config.file=/etc/alertmanager/alertmanager.yml --storage.path=/alertmanager
