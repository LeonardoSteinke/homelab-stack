# Instalar o HomeLab

## Você precisa de

- Uma máquina **dedicada** com Linux x86-64 (Ubuntu ou Debian). O meu tem 8 GB de memória.
- [Docker](https://docs.docker.com/engine/install/) com o plugin Compose, Python 3, `openssl`, `curl` e `sudo`.
- Espaço em disco para os filmes, além de uns 10 GB para os serviços.

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER      # depois saia e entre de novo na sessão
```

## Instalar

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git && cd homelab-stack
bash setup.sh
```

O instalador mostra a lista de opcionais. Digite os números para ligar ou desligar e Enter para seguir.

| Serviço | Para que serve | |
|---|---|---|
| Jellyfin, Prowlarr, Radarr, Sonarr, Bazarr, qBittorrent | achar, baixar, legendar e assistir | **essencial** |
| `rede` | endereços `.lab` e bloqueio de anúncios (Pi-hole e nginx) | recomendado |
| `homarr` | painel inicial com atalhos | opcional |
| `portainer` | painel do Docker | opcional |
| `flaresolverr` | abre indexadores protegidos pelo Cloudflare | opcional |
| `monitoramento` | gráficos, registros e alertas; precisa do bot do Telegram | opcional |
| `tailscale` | acesso de fora, só para os seus aparelhos | opcional |
| `cloudflare` | acesso pela internet, com domínio próprio | opcional |
| `marvin` | assistente no Telegram; precisa do Codex CLI | opcional |

Sem perguntas: `bash setup.sh --opcionais rede,homarr` (ou `nenhum`).

### O que ele faz

1. Confere a máquina e detecta IP, usuário e placa de vídeo.
2. Cria o `.env`, com senhas aleatórias.
3. Com `rede`, libera a porta 53, que o Pi-hole usa.
4. Sobe os serviços escolhidos.
5. Liga um ao outro: qBittorrent no Radarr e no Sonarr, os dois no Prowlarr e no Bazarr, legendas em português, e o perfil de qualidade 720p/1080p com as regras de áudio.

Pode rodar de novo quando quiser, para mudar os opcionais ou depois de atualizar. Ele não desfaz o que você ajustou pelo site. Um opcional desligado para de subir, mas o container antigo continua até você rodar `docker compose rm -sf <serviço>`.

## Primeiro acesso

Os endereços aparecem no fim da instalação. As senhas do qBittorrent e do Pi-hole estão no `.env`.

1. **Jellyfin** (`:8096`): crie a sua conta e adicione as bibliotecas `/media/filmes` e `/media/series`.
2. **Radarr** (`:7878`), **Sonarr** (`:8989`) e **Prowlarr** (`:9696`): crie um usuário em cada um.
3. **Prowlarr → Indexers**: adicione os indexadores. Eles aparecem sozinhos no Radarr e no Sonarr.
4. **Radarr**: adicione um filme com o perfil `HD - 720p/1080p` e acompanhe em **Activity**.
5. **Homarr** (`:7575`), se instalou: siga a criação da conta e monte o painel.

Com placa de vídeo Intel, ligue **VA-API** em Jellyfin → Painel → Reprodução.

## Endereços `.lab`

Os nomes só funcionam em quem usa o Pi-hole como DNS:

- **Em casa:** ponha o IP do servidor como DNS no roteador ou em cada aparelho. Reserve esse IP no roteador, para ele não mudar.
- **Com Tailscale:** em [admin/dns](https://login.tailscale.com/admin/dns), use **Add nameserver → Custom**, com o IP de `tailscale ip -4`, e em **Restrict to domain** escreva `lab`. Funciona em casa e fora, sem mexer no roteador.

## Acesso pela internet

Com `cloudflare`, o instalador pede o token de um túnel, criado em **Zero Trust → Networks → Tunnels** (é preciso ter um domínio no Cloudflare). Lá mesmo, em **Public Hostname**, aponte `jellyfin.seudominio.com.br` para `http://jellyfin:8096`. Publique só o que tem login próprio e senha forte.

## Marvin

Precisa do token de um bot do [@BotFather](https://t.me/BotFather), do seu ID e do Codex CLI autenticado no seu usuário. Os detalhes estão em [bot/README.md](../bot/README.md).

## Atualizar

```bash
git pull
docker compose pull && docker compose up -d
```

## Backup

`./backup.sh` copia configurações, `.env` e bancos para `~/backups/homelab`, e guarda os sete últimos. **Filmes, downloads e fotos não entram.** Leve uma cópia para outro disco.

## Problemas comuns

| O que aparece | O que fazer |
|---|---|
| `O Docker não respondeu` | Entre no grupo `docker` (acima) e abra a sessão de novo. |
| `port is already allocated` | Outro programa usa a porta. Veja qual com `sudo ss -ltnp`. |
| Porta 53 em uso | Rode o `setup.sh` de novo; se continuar, há outro servidor DNS na máquina. |
| `Ficou faltando: ...` | Espere um minuto e rode `python3 instalador/provisionar.py`. |
| `já tem outra senha` no qBittorrent | Ponha a senha certa em `QBITTORRENT_PASSWORD` no `.env` e repita. |
| Nome `.lab` não abre | O aparelho não está usando o Pi-hole como DNS. Teste pelo IP com a porta. |
| Filme não aparece no Jellyfin | Painel → Bibliotecas → **Buscar em todas as bibliotecas**. |
| Legenda não baixa | Bazarr → System → Providers mostra o motivo. A conta gratuita tem limite diário. |
| Permissão negada em `media` ou `downloads` | `sudo chown -R $USER: media downloads` |
| Outra coisa | `docker compose logs --tail 50 <serviço>` |

Para parar tudo: `docker compose down`. Seus dados continuam guardados.
