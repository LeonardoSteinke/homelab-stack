#!/usr/bin/env bash
# Backup diário do homelab: dumps de banco, configs dos serviços, .env e dados dos projetos.
# Não inclui mídia (media/, downloads/) nem fotos do Immich (projects/immich/library).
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

if docker ps --format '{{.Names}}' | grep -qx mockingbird-postgres; then
  log "Mockingbird (PostgreSQL)"
  docker exec mockingbird-postgres sh -c 'exec pg_dumpall -U "$POSTGRES_USER"' \
    | gzip > "$TMP/mockingbird_postgres.sql.gz"
fi

if docker ps --format '{{.Names}}' | grep -qx immich_postgres; then
  # Metadados do Immich (álbuns, rostos nomeados, favoritos). As fotos em
  # projects/immich/library NÃO entram aqui — copiar para disco externo/nuvem.
  log "Immich (PostgreSQL)"
  docker exec immich_postgres sh -c 'exec pg_dumpall --clean --if-exists -U "$POSTGRES_USER"' \
    | gzip > "$TMP/immich_postgres.sql.gz"
fi

log "Configs, .env e dados dos projetos"
# Roda como root num container descartável para ler arquivos de www-data/root.
docker run --rm \
  -v "$ROOT:/src:ro" -v "$TMP:/dst" \
  alpine:3 sh -c '
    set -e
    cd /src
    tar czf /dst/files.tar.gz \
      --exclude="config/jellyfin/cache" --exclude="config/jellyfin/transcodes" \
      --exclude="config/*/logs" --exclude="config/*/MediaCover" \
      --exclude="config/jellyfin/metadata" \
      --exclude="config/pihole/etc-pihole/pihole-FTL.db" --exclude="config/pihole/etc-pihole/gravity*.db*" \
      --exclude="config/pihole/etc-pihole/listsCache" \
      --exclude="bot/venv" --exclude="*/__pycache__" \
      --exclude="*.log" --exclude="*/node_modules" \
      .env config bot observability \
      $(ls -d projects/*/.env projects/*/docker-compose.yml projects/*/data \
        projects/projetos.json livros/PENDENCIAS.md CLAUDE.local.md 2>/dev/null)
    chown -R '"$(id -u):$(id -g)"' /dst
  '

mv "$TMP" "$DEST"
trap - ERR
log "OK: $DEST ($(du -sh "$DEST" | cut -f1))"

# Mantém os $KEEP_DAYS backups mais recentes (um por dia). Por contagem, não por
# idade: o `-mtime +N` do find arredonda para dias inteiros e guardava N+2.
log "Mantendo os $KEEP_DAYS backups mais recentes"
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??_*' -printf '%f\n' \
  | sort -r | tail -n +"$((KEEP_DAYS + 1))" \
  | while read -r old; do rm -rf -- "${BACKUP_DIR:?}/$old"; done
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '*.partial' -exec rm -rf {} +
