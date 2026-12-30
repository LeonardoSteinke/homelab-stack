#!/bin/bash
# encode_light.sh — Cria versão leve de filmes usando H264 VAAPI (CQP).
#
# Cada filme pesado ganha um arquivo "<nome> [light].mkv" na mesma pasta.
# O Jellyfin exibe ambos como versões alternativas do mesmo filme quando
# "Mesclar múltiplas versões" está ativo na biblioteca.
#
# Uso:
#   ./encode_light.sh                      # varre toda a biblioteca
#   ./encode_light.sh "caminho/filme.mkv"  # arquivo específico
#   ./encode_light.sh "caminho/pasta/"     # pasta específica
#
# Variáveis de controle (prefixe o comando):
#   THRESHOLD=4000   kbps mínimo para processar (padrão: 4000)
#   QP=26            qualidade (18=excelente … 28=leve; padrão: 26 ≈ 4–6 Mbps)
#   DRY_RUN=1        lista o que seria feito sem encodar
#   VAAPI=/dev/dri/renderD128   device VAAPI (padrão: renderD128)

set -euo pipefail

MEDIA_DIR="${MEDIA_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/media/filmes}"
VAAPI="${VAAPI:-/dev/dri/renderD128}"
QP="${QP:-26}"
THRESHOLD="${THRESHOLD:-4000}"   # kbps
DRY_RUN="${DRY_RUN:-0}"

GREEN='\033[0;32m' YELLOW='\033[1;33m' RED='\033[0;31m' NC='\033[0m'
ok()   { echo -e "${GREEN}✅ $*${NC}"; }
warn() { echo -e "${YELLOW}⚠️  $*${NC}"; }
info() { echo -e "   $*"; }

# ─── Verificações iniciais ────────────────────────────────────────────────────

if ! command -v ffmpeg &>/dev/null || ! command -v ffprobe &>/dev/null; then
    echo -e "${RED}ffmpeg não encontrado. Instale: sudo apt install ffmpeg${NC}"
    exit 1
fi

if [[ ! -c "$VAAPI" ]]; then
    echo -e "${RED}VAAPI device não encontrado: $VAAPI${NC}"
    exit 1
fi

# ─── Encode de um arquivo ────────────────────────────────────────────────────

encode_file() {
    local input="$1"
    local dir name output bitrate_bps bitrate_kbps

    dir="$(dirname "$input")"
    name="$(basename "${input%.*}")"
    output="${dir}/${name} [light].mkv"

    # Pula se já existe
    if [[ -f "$output" ]]; then
        info "já existe: $(basename "$output")"
        return 0
    fi

    # Lê bitrate
    bitrate_bps=$(ffprobe -v quiet \
        -show_entries format=bit_rate \
        -of default=noprint_wrappers=1:nokey=1 \
        "$input" 2>/dev/null || echo 0)
    bitrate_kbps=$(( ${bitrate_bps:-0} / 1000 ))

    if (( bitrate_kbps < THRESHOLD )); then
        info "${bitrate_kbps} kbps — abaixo do limite (${THRESHOLD} kbps), pulando"
        return 0
    fi

    echo
    echo "📽  $(basename "$input")"
    info "Bitrate original: ${bitrate_kbps} kbps"
    info "Saída: $(basename "$output")"

    if [[ "$DRY_RUN" == "1" ]]; then
        warn "DRY_RUN ativo — nada será encodado"
        return 0
    fi

    # Escolhe faixa de áudio: pt-BR se existir, senão a primeira disponível.
    local audio_map="-map 0:a:0"
    if ffprobe -v quiet -show_streams -select_streams a "$input" 2>/dev/null \
            | grep -qi "language=por"; then
        audio_map="-map 0:a:m:language:por"
        info "Áudio pt-BR detectado."
    fi

    # probesize alto para arquivos com legendas PGS (evita "unspecified size").
    # -vaapi_device: garante que hwupload encontre o device mesmo sem hwaccel decode.
    ffmpeg -hide_banner -loglevel warning -stats \
        -probesize 100M -analyzeduration 100M \
        -vaapi_device "$VAAPI" \
        -i "$input" \
        -vf 'format=nv12,hwupload' \
        -c:v h264_vaapi -qp "$QP" \
        -c:a aac -b:a 192k -ac 2 \
        -map 0:v:0 \
        $audio_map \
        -map_chapters 0 \
        -movflags +faststart \
        "$output"

    local out_size out_kbps
    out_size=$(du -sh "$output" 2>/dev/null | cut -f1)
    out_kbps=$(ffprobe -v quiet \
        -show_entries format=bit_rate \
        -of default=noprint_wrappers=1:nokey=1 \
        "$output" 2>/dev/null || echo 0)
    out_kbps=$(( ${out_kbps:-0} / 1000 ))

    ok "Pronto: ${out_size}  ${out_kbps} kbps  (era ${bitrate_kbps} kbps)"
}

# ─── Main ────────────────────────────────────────────────────────────────────

TARGET="${1:-$MEDIA_DIR}"

echo "═══════════════════════════════════════════════════"
echo " encode_light.sh"
echo " Threshold : ≥ ${THRESHOLD} kbps"
echo " Qualidade : QP ${QP}  (VAAPI H264 CQP)"
echo " VAAPI     : ${VAAPI}"
[[ "$DRY_RUN" == "1" ]] && echo " Modo      : DRY RUN (sem encode)"
echo "═══════════════════════════════════════════════════"

if [[ -f "$TARGET" ]]; then
    encode_file "$TARGET"
else
    mapfile -t files < <(find "$TARGET" \( -name "*.mkv" -o -name "*.mp4" \) \
        ! -name "* [light].*" | sort)
    echo "Filmes encontrados: ${#files[@]}"
    for f in "${files[@]}"; do
        encode_file "$f"
    done
fi

echo
ok "Tudo pronto."
echo
echo "Próximos passos no Jellyfin:"
echo "  1. Dashboard → Biblioteca → (sua biblioteca) → ⚙️ Editar"
echo "  2. Aba 'Avançado' → ativar 'Mesclar versões do mesmo filme'"
echo "  3. Dashboard → Varredura de biblioteca"
echo "  Ao reproduzir: botão ⋮ → 'Versões' para escolher original ou light"
