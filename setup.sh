#!/usr/bin/env bash
# Instala o HomeLab: pergunta o que você quer, sobe os serviços e liga um ao outro.
#   bash setup.sh                                   perguntando
#   bash setup.sh --servicos fotos,rede             sem perguntar
# Pode ser repetido: mantém o .env e o que já foi configurado.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

VERDE=$'\033[0;32m'; AMARELO=$'\033[1;33m'; AZUL=$'\033[0;34m'; VERMELHO=$'\033[0;31m'; N=$'\033[0m'
ok()    { echo "${VERDE}[✓]${N} $*"; }
aviso() { echo "${AMARELO}[!]${N} $*"; }
erro()  { echo "${VERMELHO}[✗]${N} $*" >&2; exit 1; }
passo() { echo; echo "${AZUL}── $* ──${N}"; }
tem()   { [[ ",$OPC," == *",$1,"* ]]; }
systemd() { [[ -d /run/systemd/system ]]; }

NOMES=(filmes fotos livros rede homarr portainer flaresolverr monitoramento cloudflare tailscale marvin)
TEXTO=("Filmes e séries (Jellyfin, Radarr, Sonarr, Prowlarr, Bazarr e qBittorrent)"
       "Fotos do celular (Immich; reserve uns 4 GB de memória)"
       "Livros e envio ao Kindle (Calibre-Web)"
       "Endereços .lab e bloqueio de anúncios (Pi-hole e nginx)"
       "Painel inicial com atalhos (Homarr)"
       "Painel do Docker (Portainer)"
       "Abre indexadores de filmes protegidos pelo Cloudflare (FlareSolverr)"
       "Gráficos, registros e alertas no Telegram (Grafana e outros 7)"
       "Acesso pela internet com domínio próprio (Cloudflare Tunnel)"
       "Acesso de fora só para os seus aparelhos (Tailscale)"
       "Assistente no Telegram (Marvin)")

PERGUNTA=1; OPC=""
while (($#)); do case "$1" in
  --servicos) [[ $# -ge 2 ]] || erro "Faltou a lista depois de --servicos"; OPC="$2"; PERGUNTA=0; shift 2 ;;
  -h|--help) sed -n '2,5p' "$0" | sed 's/^# \?//'; echo "Serviços: ${NOMES[*]}"; exit 0 ;;
  *) erro "Opção desconhecida: $1 (veja --help)" ;;
esac; done
L=""; for o in ${OPC//,/ }; do
  [[ " ${NOMES[*]} " == *" $o "* ]] || erro "Serviço desconhecido: $o. Use: ${NOMES[*]}"
  [[ ",$L," == *",$o,"* ]] || L="${L:+$L,}$o"
done; OPC="$L"

# ── .env ──
le() { [[ -f .env ]] || return 0; local v; v="$(grep -m1 "^$1=" .env | cut -d= -f2- || true)"; [[ "$v" == \'*\' ]] && v="${v:1:-1}"; printf '%s' "$v"; }
grava() { # grava CHAVE VALOR; aspas simples só quando preciso
  [[ "$2" != *\'* && "$2" != *$'\n'* ]] || erro "$1 não pode ter aspas simples"
  CHAVE="$1" VALOR="$2" python3 - <<'PY'
import os, re
k, v = os.environ['CHAVE'], os.environ['VALOR']
if v and not re.fullmatch(r'[\w.,:/@+=-]+', v): v = f"'{v}'"
l = open('.env', encoding='utf-8').read().splitlines(); i = next((n for n, x in enumerate(l) if x.startswith(k + '=')), None)
if i is None: l.append(f'{k}={v}')
else: l[i] = f'{k}={v}'
open('.env', 'w', encoding='utf-8').write('\n'.join(l) + '\n')
PY
}
padrao() { [[ -n "$(le "$1")" ]] || grava "$1" "$2"; }
pede() { # pede CHAVE "texto" [segredo]
  ((PERGUNTA)) && [[ -z "$(le "$1")" ]] || return 0
  local v; if [[ -n "${3:-}" ]]; then read -rsp "  $2: " v; echo; else read -rp "  $2: " v; fi
  [[ -z "$v" ]] || grava "$1" "$v"
}
falta() { ((PERGUNTA)) && [[ -z "$(le "$1")" ]]; }
senha() { openssl rand -hex 12; }

# ── 1 ──
passo "1/6 · Conferindo a máquina"
[[ "$(id -u)" != 0 || -n "${PERMITE_ROOT:-}" ]] || erro "Rode com o seu usuário, sem sudo."
for c in docker python3 openssl curl ip; do command -v "$c" >/dev/null || erro "Falta instalar: $c"; done
docker info >/dev/null 2>&1 || erro "O Docker não respondeu. Está ligado, e o seu usuário está no grupo docker? (sudo usermod -aG docker \$USER e entre de novo)"
docker compose version >/dev/null 2>&1 || erro "Falta o plugin Docker Compose."
[[ "$(uname -m)" == x86_64 ]] || aviso "Só foi testado em x86-64."
ok "Docker $(docker version --format '{{.Server.Version}}')"

# ── 2 ──
passo "2/6 · O que instalar"
if ((PERGUNTA)); then
  if [[ -f .env ]] && [[ -n "$(le SERVICOS)" ]]; then OPC="$(le SERVICOS)"; else OPC="filmes,rede"; fi
  while :; do
    echo; for i in "${!NOMES[@]}"; do tem "${NOMES[i]}" && m="${VERDE}x${N}" || m=" "; printf '  %2d. [%s] %s\n' "$((i + 1))" "$m" "${TEXTO[i]}"; done
    read -rp "  Números para ligar ou desligar, ou Enter para seguir: " r; [[ -n "$r" ]] || break
    for n in ${r//,/ }; do
      [[ "$n" =~ ^[0-9]+$ ]] && ((10#$n >= 1 && 10#$n <= ${#NOMES[@]})) || { aviso "Ignorado: $n"; continue; }
      o="${NOMES[10#$n - 1]}"; if tem "$o"; then OPC=",$OPC,"; OPC="${OPC/,$o,/,}"; else OPC="$OPC,$o"; fi
      OPC="$(tr -s , <<<"$OPC" | sed 's/^,//; s/,$//')"
    done
  done
fi
[[ -n "$OPC" ]] || erro "Escolha pelo menos um serviço."
if tem flaresolverr && ! tem filmes; then erro "flaresolverr só serve junto com filmes."; fi
ok "Serviços: $OPC"

# ── 3 ──
passo "3/6 · Configuração"
NOVO=0; [[ -f .env ]] || { cp .env.example .env; chmod 600 .env; NOVO=1; }
((NOVO)) && { grava PUID "$(id -u)"; grava PGID "$(id -g)"; }
IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "src" && !v) v=$(i+1)} END {print v}')"
[[ -n "$IP" ]] || erro "Não achei o IP desta máquina na rede."
grava LOCAL_IP "$IP"; grava SERVER_IP "$IP"; grava SERVICOS "$OPC"
padrao HOMARR_SECRET_KEY "$(openssl rand -hex 32)"
padrao QBITTORRENT_USER admin; padrao QBITTORRENT_PASSWORD "$(senha)"
padrao PIHOLE_PASSWORD "$(senha)"; padrao POSTGRES_LAB_PASSWORD "$(senha)"

# aceleração de vídeo: usa a GPU se houver, com os grupos desta máquina
if [[ -e /dev/dri/renderD128 ]]; then
  grava DRI_DEVICE /dev/dri; grava RENDER_GID "$(stat -c %g /dev/dri/renderD128)"
  for c in /dev/dri/card*; do [[ -e "$c" ]] && { grava VIDEO_GID "$(stat -c %g "$c")"; break; }; done
else grava DRI_DEVICE /dev/null; ! tem filmes || aviso "Sem GPU para vídeo: o Jellyfin vai converter pelo processador."; fi

if tem filmes; then
  falta OPENSUBTITLES_USER && echo "  Conta gratuita do opensubtitles.com, para as legendas (Enter pula):"
  pede OPENSUBTITLES_USER "Usuário"; [[ -z "$(le OPENSUBTITLES_USER)" ]] || pede OPENSUBTITLES_PASS "Senha" s
fi
if tem marvin || tem monitoramento; then
  falta TELEGRAM_USER_ID && echo "  Telegram: crie o bot no @BotFather e descubra o seu ID no @userinfobot."
  pede TELEGRAM_TOKEN "Token do bot" s; pede TELEGRAM_USER_ID "Seu ID numérico"
fi
if tem cloudflare; then
  falta CLOUDFLARE_TUNNEL_TOKEN && echo "  Cloudflare: em Zero Trust → Networks → Tunnels, crie um túnel do tipo Docker e copie o token."
  pede CLOUDFLARE_TUNNEL_TOKEN "Token do túnel" s
fi
for par in marvin:TELEGRAM_TOKEN marvin:TELEGRAM_USER_ID monitoramento:TELEGRAM_TOKEN monitoramento:TELEGRAM_USER_ID cloudflare:CLOUDFLARE_TUNNEL_TOKEN; do
  tem "${par%%:*}" && [[ -z "$(le "${par#*:}")" ]] && erro "${par%%:*} precisa de ${par#*:} no .env. Preencha e rode de novo."
done
PERFIS=""; for o in filmes rede homarr portainer flaresolverr monitoramento cloudflare; do
  tem "$o" || continue; [[ "$o" == monitoramento ]] && p=observability || p="$o"; PERFIS="${PERFIS:+$PERFIS,}$p"
done
grava COMPOSE_PROFILES "$PERFIS"
REDE_DOCKER="$(docker compose --profile '*' config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["networks"]["media_net"]["name"])')"
CPUS="$(nproc)"
novo() { [[ -f "$1" ]] || { (umask 077; cat > "$1"); return; }; cat >/dev/null; }   # nunca sobrescreve
if tem fotos; then
  mkdir -p projects/immich/library
  novo projects/immich/.env <<ENV
IMMICH_VERSION=v3
TZ=$(le TZ)
UPLOAD_LOCATION=./library
DB_DATA_LOCATION=./postgres
DB_PASSWORD=$(senha)
DB_USERNAME=postgres
DB_DATABASE_NAME=immich
MACHINE_LEARNING_WORKERS=1
MACHINE_LEARNING_REQUEST_THREADS=1
MACHINE_LEARNING_MODEL_TTL=300
IMMICH_CPUS=$((CPUS < 3 ? CPUS : 3))
IMMICH_ML_CPUS=$((CPUS < 2 ? CPUS : 2))
PROXY_NETWORK=$REDE_DOCKER
ENV
fi
if tem livros; then
  mkdir -p projects/calibre/data/{config,library,ingest}
  novo projects/calibre/.env <<ENV
PUID=$(le PUID)
PGID=$(le PGID)
TZ=$(le TZ)
CALIBRE_CPUS=$((CPUS < 2 ? CPUS : 2))
CWA_ADMIN_PASSWORD=$(senha)-Aa1
PROXY_NETWORK=$REDE_DOCKER
ENV
fi
ok ".env pronto"

# ── 4 ──
passo "4/6 · Preparando o sistema"
if tem filmes; then mkdir -p config/{prowlarr,radarr,sonarr,qbittorrent,jellyfin,bazarr} media/{filmes,series,musicas} downloads; fi
mkdir -p config/{portainer,homarr/appdata} config/nginx-proxy/{conf.d,ssl} config/pihole/{etc-pihole,etc-dnsmasq.d}
if tem tailscale; then
  command -v tailscale >/dev/null || { echo "  Instalando o Tailscale..."; curl -fsSL https://tailscale.com/install.sh | sudo sh >/dev/null; }
  tailscale ip -4 >/dev/null 2>&1 || { echo "  Abra o link abaixo no navegador para entrar na sua conta:"; sudo tailscale up --accept-dns=false; }
  grava TAILSCALE_IP "$(tailscale ip -4 | head -1)"; ok "Tailscale: $(le TAILSCALE_IP)"
fi
if tem rede; then
  if systemd && systemctl is-active --quiet systemd-resolved && ! grep -rqs '^DNSStubListener=no' /etc/systemd/resolved.conf /etc/systemd/resolved.conf.d; then
    echo "  O Pi-hole precisa da porta 53, hoje usada pelo DNS do sistema. Vou liberar (pede a sua senha)."
    sudo mkdir -p /etc/systemd/resolved.conf.d
    printf '[Resolve]\nDNSStubListener=no\n' | sudo tee /etc/systemd/resolved.conf.d/homelab.conf >/dev/null
    sudo ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf; sudo systemctl restart systemd-resolved
  fi
  # Com Tailscale, os nomes .lab apontam para ele e valem dentro e fora de casa.
  # Sem, apontam para o IP da rede, que o update-local-ip.sh mantém em dia.
  if [[ -n "$(le TAILSCALE_IP)" ]]; then echo "address=/lab/$(le TAILSCALE_IP)" > config/pihole/etc-dnsmasq.d/02-lab.conf
  else rm -f config/pihole/etc-dnsmasq.d/02-lab.conf; fi
  if [[ ! -f config/nginx-proxy/ssl/cert.pem ]]; then
    openssl req -x509 -nodes -days 3650 -newkey rsa:2048 -keyout config/nginx-proxy/ssl/key.pem -out config/nginx-proxy/ssl/cert.pem \
      -subj "/O=HomeLab/CN=home.lab" -addext "subjectAltName=DNS:lab,DNS:*.lab,DNS:localhost,IP:$IP" 2>/dev/null
    ok "Certificado local criado"
  fi
fi
if tem monitoramento; then
  install -d -m 700 observability/secrets; f=observability/secrets/grafana_admin_password
  [[ -s "$f" ]] || (umask 077; senha > "$f")
  docker run --rm -v "$PWD/observability/secrets:/s" alpine:3 chown 472 /s/grafana_admin_password   # usuário do Grafana
  mkdir -p observability/prometheus/alvos
  U=(grafana:3000/api/health)
  if tem filmes; then U+=(jellyfin:8096/health radarr:7878/ping sonarr:8989/ping prowlarr:9696/ping bazarr:6767 qbittorrent:8080); fi
  if tem homarr; then U+=(homarr:7575); fi
  if tem livros; then U+=(calibre_web:8083/login); fi
  { echo "- targets:"; printf '    - http://%s\n' "${U[@]}"; } > observability/prometheus/alvos/http.yml
  if tem fotos; then printf -- '- targets: [http://immich_server:2283/api/server/ping]\n' > observability/prometheus/alvos/immich.yml; else rm -f observability/prometheus/alvos/immich.yml; fi
  if tem rede; then printf -- '- targets: [http://nginx-proxy]\n' > observability/prometheus/alvos/nginx.yml; printf -- '- targets: [http://pihole/api/info/version]\n' > observability/prometheus/alvos/pihole.yml
  else rm -f observability/prometheus/alvos/{nginx,pihole}.yml; fi
fi
ok "Pastas e rede prontas"

# ── 5 ──
passo "5/6 · Subindo os serviços"
echo "  Na primeira vez baixa alguns GB; pode demorar."
[[ -z "$PERFIS" ]] || docker compose up -d
# Só fotos ou livros: a rede que os une ao resto ainda não existe.
docker network inspect "$REDE_DOCKER" >/dev/null 2>&1 || docker network create --label "com.docker.compose.project=${REDE_DOCKER%_media_net}" --label com.docker.compose.network=media_net "$REDE_DOCKER" >/dev/null
if tem fotos; then docker compose --project-directory projects/immich up -d; fi
if tem livros; then docker compose --project-directory projects/calibre up -d; fi
ok "Containers no ar"

# ── 6 ──
passo "6/6 · Ligando um serviço ao outro"
FALTOU=0; python3 instalador/provisionar.py || FALTOU=1
if tem rede; then
  for _ in $(seq 40); do docker exec pihole pihole status >/dev/null 2>&1 && break; sleep 3; done
  docker exec pihole pihole setpassword "$(le PIHOLE_PASSWORD)" >/dev/null 2>&1 && ok "Pi-hole: senha definida" || aviso "Pi-hole: defina a senha com: docker exec -it pihole pihole setpassword"
fi
if systemd; then ./update-local-ip.sh --apply && ./update-local-ip.sh --install || aviso "O acompanhamento do IP não foi instalado."
else ./update-local-ip.sh --apply || true; aviso "Sem systemd: o IP não será acompanhado sozinho."; fi
if tem marvin; then
  if systemd; then bash bot/install-host.sh && systemctl --user restart telegram-bot; else aviso "O Marvin precisa de systemd."; fi
fi

echo; echo "${VERDE}── Pronto ──${N}"
end() { local alvo="http://$IP:$2"; tem rede && [[ -n "${3:-}" ]] && alvo="$alvo  ou  http://$3"; printf '  %-12s %s\n' "$1" "$alvo"; }
if tem filmes; then end Jellyfin 8096 jellyfin.lab; end Radarr 7878 radarr.lab; end Sonarr 8989 sonarr.lab; end Prowlarr 9696 prowlarr.lab; end Bazarr 6767 bazarr.lab; end qBittorrent 8080 qbit.lab; fi
if tem fotos; then end Immich 2283 immich.lab; fi
if tem livros; then end Calibre-Web 8083 livros.lab; fi
if tem homarr; then end Homarr 7575 home.lab; fi
if tem portainer; then end Portainer 9000; fi
if tem rede; then end Pi-hole 8053/admin pihole.lab; fi
if tem monitoramento; then end Grafana 3001 grafana.lab; fi

S=(); if tem filmes; then S+=("qBittorrent: usuário $(le QBITTORRENT_USER), senha em QBITTORRENT_PASSWORD, no .env"); fi
if tem livros; then S+=("Calibre-Web: usuário admin, senha em CWA_ADMIN_PASSWORD, no projects/calibre/.env"); fi
if tem rede; then S+=("Pi-hole: senha em PIHOLE_PASSWORD, no .env"); fi
if tem monitoramento; then S+=("Grafana: usuário admin, senha em observability/secrets/grafana_admin_password"); fi
if ((${#S[@]})); then echo; echo "  Senhas criadas:"; printf '    - %s\n' "${S[@]}"; fi

A=()
if tem filmes; then A+=("Jellyfin: crie a sua conta e adicione as pastas /media/filmes e /media/series."
  "Radarr, Sonarr e Prowlarr: crie um usuário no primeiro acesso."
  "Prowlarr → Indexers: adicione os indexadores. Eles aparecem sozinhos no Radarr e no Sonarr."); fi
if tem fotos; then A+=("Immich: crie a sua conta, instale o app no celular e ligue o backup. As fotos ficam em projects/immich/library e NÃO entram no backup.sh: copie-as para outro disco."); fi
if tem livros; then A+=("Calibre-Web: para enviar ao Kindle, configure o e-mail (livros/README.md)."); fi
if tem homarr; then A+=("Homarr: crie a sua conta e monte o painel."); fi
if tem portainer; then A+=("Portainer: crie a conta nos primeiros minutos; depois ele se tranca (docker restart portainer)."); fi
if tem rede; then A+=("Para usar os nomes .lab, ponha $(le TAILSCALE_IP | grep . || echo "$IP") como DNS (docs/INSTALACAO.md)."); fi
if ((${#A[@]})); then echo; echo "  Agora é com você:"; for i in "${!A[@]}"; do echo "    $((i + 1)). ${A[i]}"; done; fi
((FALTOU == 0)) || { aviso "Alguma ligação falhou; veja as mensagens acima."; exit 1; }
