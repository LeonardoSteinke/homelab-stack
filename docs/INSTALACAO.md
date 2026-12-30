# Instalar o HomeLab

Stack self-hosted de streaming, downloads automatizados, legendas e armazenamento pessoal, rodando em Linux com Docker Compose.

## Serviços

| Serviço | Função | Porta |
|---|---|---|
| Prowlarr | Gerenciador de indexadores | 9696 |
| Radarr | Automação de filmes | 7878 |
| Sonarr | Automação de séries | 8989 |
| Bazarr | Legendas automáticas pt-BR | 6767 |
| qBittorrent | Cliente de download | 8080 |
| Jellyfin | Media server principal | 8096 |
| Homarr | Dashboard (atalhos pros serviços) | 7575 |
| Pi-hole | DNS + bloqueio de anúncios + resolver `.lab` | 8053 (web), 53 (DNS) |
| Portainer | Gerência de containers | 9000 |
| nginx-proxy | Proxy reverso (`.lab` + HTTPS local) | 80, 443 |

Fora do compose, rodando no **host**: o **bot do Telegram (Marvin)** e o **Tailscale**
(VPN). Veja as seções dedicadas mais abaixo e `bot/README.md`.

---

## Pré-requisitos

```bash
# Docker (Ubuntu/Debian)
curl -fsSL https://get.docker.com | sudo bash
sudo usermod -aG docker $USER
newgrp docker

# Verificar
docker compose version
python3 --version
```

---

## Instalação

### 1. Clonar o repositório

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git ~/HomeLab
cd ~/HomeLab
```

### 2. Rodar o setup

```bash
bash setup.sh
```

O script executa tudo automaticamente em 7 fases. A fase 7 tem etapas interativas descritas abaixo.

---

## O que o script faz automaticamente

| Fase | O que acontece |
|---|---|
| 1 | Gera `.env` pedindo senhas uma única vez |
| 2 | Desativa DNSStubListener do systemd-resolved (libera porta 53 para Pi-hole) |
| 3 | Gera certificado SSL autoassinado para HTTPS local |
| 4 | Cria todas as pastas necessárias |
| 5 | Sobe todos os containers com `docker compose up -d` |
| 6 | Provisiona Radarr (qualidade, root folder, lista Letterboxd), Sonarr, Pi-hole, Bazarr (provedores, ffsubsync) |
| 7 | Configura o Cloudflare Tunnel e Tailscale *(etapas manuais)* |

---

## Fase 7a — Cloudflare Tunnel *(1 ação manual — ~2 minutos)*

Expõe os serviços via domínio público sem abrir portas no roteador.

**Pré-requisitos:**
- Conta no Cloudflare (gratuita)
- Domínio gerenciado pelo Cloudflare (nameservers apontando para o Cloudflare)

**Quando o script pausar:**

1. O terminal vai exibir uma URL como `https://dash.cloudflare.com/...`

2. Abra o link no navegador
3. Selecione seu domínio na lista
4. Clique em **Authorize**
5. Volte ao terminal e pressione Enter

O script cria o tunnel, gera o `config.yml` e os registros DNS automaticamente para:
- `home.seu-dominio.com.br`
- `jellyfin.seu-dominio.com.br`

---

## Fase 7b — Tailscale *(1 ação manual — ~1 minuto)*

VPN privada que permite acessar a rede de casa de qualquer lugar e usar o Pi-hole em todos os dispositivos sem mexer no roteador.

**Quando o script pausar:**

1. O terminal vai exibir uma URL como:
   ```
   https://login.tailscale.com/a/XXXXXXXX
   ```
2. Abra no navegador e faça login com Google
3. O servidor aparece como um dispositivo na sua rede Tailscale

Setup atual (subir/reconfigurar manualmente, se preciso):
```bash
sudo tailscale up --advertise-routes=192.168.0.0/24 --ssh
```
Troque a faixa pela da sua rede. Isso liga o **Tailscale SSH** e anuncia a LAN como subnet router. Requer IP
forwarding (persistido em `/etc/sysctl.d/99-tailscale.conf`).

**Aponte os nomes `.lab` para o seu servidor.** Descubra o IP com `tailscale ip -4`, troque o que está em `config/pihole/etc-dnsmasq.d/02-lab.conf` e em `TAILSCALE_IP` no `.env`, e rode `docker compose restart pihole`.

**1 passo no painel Tailscale para os nomes `.lab` funcionarem (split DNS):**

- Acesse **https://login.tailscale.com/admin/dns** → **Nameservers** →
  **Add nameserver** → **Custom**
- IP = IP Tailscale do servidor (ex: `100.x.x.x`)
- Ative **Restrict to domain** e coloque: `lab`

Assim a tailnet resolve `*.lab` pelo Pi-hole (que devolve o IP Tailscale do nó),
**sem mexer no roteador** e sem precisar aprovar subnet route — os nomes apontam
pro próprio nó. (A aprovação de subnet route em **admin/machines → Edit route
settings** só é necessária para alcançar *outros* aparelhos da LAN.)

Com Tailscale ligado em qualquer dispositivo, os serviços abrem por nome:
`http://home.lab` (dashboard), `http://jellyfin.lab`, `http://radarr.lab`, etc.
Detalhes em [`CLAUDE.md`](../CLAUDE.md) → seção "DNS `.lab` + nginx-proxy".

---

## Bot do Telegram — Marvin *(opcional, roda no host)*

Assistente privado do homelab pelo Telegram: Codex CLI GPT-6 Luna em sandbox somente leitura e transcrição de áudio com Whisper. **Não** roda em container — é serviço systemd de usuário.

```bash
cd bot
bash install-host.sh        # instala dependências Python e cria o serviço
systemctl --user start telegram-bot
journalctl --user -u telegram-bot -f
```

Pré-requisitos no `.env`: `TELEGRAM_TOKEN`, um único `TELEGRAM_USER_ID` e opcionalmente `WHISPER_MODEL`. Requer Codex CLI autenticado no usuário do serviço. Documentação completa de operação e manutenção:
**[`bot/README.md`](../bot/README.md)** e a seção "Bot Telegram (Marvin)" do [`CLAUDE.md`](../CLAUDE.md).

---

## Passos manuais restantes (pós-setup)

Estes não têm como ser automatizados pois dependem de configuração via interface:

| # | Onde | O que fazer |
|---|---|---|
| 1 | Prowlarr `:9696` → Settings → Apps | Adicionar Radarr e Sonarr com as API Keys |
| 2 | Prowlarr `:9696` → Indexers | Adicionar indexadores (YTS, 1337x, etc.) e sincronizar |
| 3 | qBittorrent `:8080` → Preferences → Web UI | Definir usuário e senha permanentes |
| 4 | Jellyfin `:8096` → Settings → Playback → Transcoding | Ativar VA-API (hardware transcoding) |

**API Keys** (necessárias para conectar Prowlarr aos \*arrs):
```bash
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/radarr/config.xml').getroot().find('ApiKey').text)"
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/sonarr/config.xml').getroot().find('ApiKey').text)"
python3 -c "import xml.etree.ElementTree as ET; print(ET.parse('./config/prowlarr/config.xml').getroot().find('ApiKey').text)"
```

---

## Certificado SSL no iOS/macOS

Para abrir os serviços por HTTPS local sem aviso de certificado:

1. Acesse `http://<SERVER_IP>/ssl/cert.pem` no Safari do iPhone
2. Vá em **Ajustes → Perfil Baixado → Instalar**
3. Depois em **Ajustes → Geral → Sobre → Conf. de Certificados** → ative o certificado

---

## Reinstalação em novo servidor

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git ~/HomeLab
cd ~/HomeLab
cp .env.example .env
# Preencher .env com as senhas (ou guardar o .env do servidor anterior de forma segura)
bash setup.sh
```

> O `.env` não é versionado. Guarde-o em um gerenciador de senhas (Vaultwarden, Bitwarden).

---

## Comandos úteis

```bash
# Status de todos os containers
docker compose ps

# Logs em tempo real
docker compose logs -f <serviço>

# Reiniciar um serviço
docker compose restart <serviço>

# Parar tudo e subir
docker compose down && docker compose up -d

# Sincronizar legenda fora do tempo
docker exec bazarr ffs "/movies/<pasta>/<video>.mkv" \
  -i "/movies/<pasta>/<legenda>.pt-BR.srt" \
  -o "/movies/<pasta>/<legenda>.pt-BR.srt"
```

---

## Troubleshooting

**Pi-hole não sobe (porta 53 em uso):**
```bash
sudo grep -q "DNSStubListener=no" /etc/systemd/resolved.conf || \
  echo -e "\n[Resolve]\nDNSStubListener=no" | sudo tee -a /etc/systemd/resolved.conf
sudo systemctl restart systemd-resolved
docker compose restart pihole
```

**Filme não aparece no Jellyfin:**
```bash
ls -lh media/filmes/
docker compose restart jellyfin
# Jellyfin: Settings → Libraries → Scan All Libraries
```

**Legenda não baixa:**
```bash
docker compose logs bazarr | tail -30
# Bazarr: Settings → Providers → verificar status
```

**ffsubsync some após recriar o container Bazarr:**
```bash
docker exec bazarr pip3 install -q ffsubsync
```

**Permissões quebradas:**
```bash
sudo chown -R $USER:$USER media/ downloads/
sudo chmod -R 755 media/ downloads/
docker compose restart radarr sonarr jellyfin
```
