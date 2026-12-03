#!/usr/bin/env bash
# Backup diário do homelab: dumps de banco, configs dos serviços, .env e dados dos projetos.
# Não inclui mídia (media/, downloads/) nem os arquivos de usuário do Nextcloud (nextcloud_data/).
# Uso: ./backup.sh            (destino padrão: ~/backups/homelab, mantém 7 dias)
#      BACKUP_DIR=/mnt/disco KEEP_DAYS=14 ./backup.sh
set -euo pipefail
umask 077

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/homelab}"
KEEP_DAYS="${KEEP_DAYS:-7}"
STAMP="$(date +%Y-%m-%d_%H%M)"
DEST="$BACKUP_DIR/$STAMP"
TMP="$DEST.partial"

log() { echo "[$(date +%T)] $*"; }
trap 'rm -rf "$TMP"; log "ERRO: backup falhou"' ERR

mkdir -p "$TMP"

log "Nextcloud (MariaDB)"
docker exec nextcloud_db sh -c \
  'exec mariadb-dump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --routines --events --all-databases' \
  | gzip > "$TMP/nextcloud_db.sql.gz"

if docker ps --format '{{.Names}}' | grep -qx mockingbird-postgres; then
  log "Mockingbird (PostgreSQL)"
  docker exec mockingbird-postgres sh -c 'exec pg_dumpall -U "$POSTGRES_USER"' \
    | gzip > "$TMP/mockingbird_postgres.sql.gz"
fi

log "Configs, .env e dados dos projetos"
# Roda como root num container descartável para ler arquivos de www-data/root.
docker run --rm \
  -v "$ROOT:/src:ro" -v "$TMP:/dst" \
  alpine:3 sh -c '
    set -e
    cd /src
    tar czf /dst/files.tar.gz \
      --exclude="config/nextcloud_db" \
      --exclude="config/nextcloud" \
      --exclude="config/jellyfin/cache" --exclude="config/jellyfin/transcodes" \
      --exclude="config/*/logs" --exclude="config/*/MediaCover" \
      --exclude="config/jellyfin/metadata" \
      --exclude="config/pihole/etc-pihole/pihole-FTL.db" --exclude="config/pihole/etc-pihole/gravity*.db*" \
      --exclude="config/pihole/etc-pihole/listsCache" \
      --exclude="bot/venv" --exclude="*/__pycache__" \
      --exclude="*.log" --exclude="*/node_modules" \
      .env config bot observability \
      $(ls -d projects/*/.env projects/*/data 2>/dev/null)
    tar czf /dst/nextcloud_config.tar.gz \
      config/nextcloud/config config/nextcloud/custom_apps config/nextcloud/themes
    chown -R '"$(id -u):$(id -g)"' /dst
  '

mv "$TMP" "$DEST"
trap - ERR
log "OK: $DEST ($(du -sh "$DEST" | cut -f1))"

log "Removendo backups com mais de $KEEP_DAYS dias"
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +"$KEEP_DAYS" -exec rm -rf {} +
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '*.partial' -exec rm -rf {} +
