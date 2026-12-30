<p align="center"><img src="assets/logo.svg" alt="HomeLab: filmes, séries, fotos e livros na sua casa" width="640"></p>

<p align="center">
  <img src="https://img.shields.io/badge/docker-compose-1f3a3d" alt="Docker Compose">
  <img src="https://img.shields.io/badge/linux-x86--64-1f3a3d" alt="Linux x86-64">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-d9603b" alt="Licença MIT"></a>
  <a href="https://buymeacoffee.com/leonardosteinke"><img src="https://img.shields.io/badge/apoiar-um%20caf%C3%A9-ffdd00?logo=buymeacoffee&logoColor=black" alt="Apoiar com um café"></a>
</p>

Sabe quando você quer ver um filme e ele não está em nenhum dos serviços que você paga? Aqui você diz o nome e o resto acontece sozinho: o servidor procura, baixa, organiza, busca a legenda em português e põe na TV. Em casa ou fora, sem abrir portas no roteador.

*Self-hosted media stack with Docker Compose: Jellyfin, the *arr apps, Pi-hole, monitoring and a Telegram assistant. Docs are in Portuguese.*

## Antes e depois

| Acontece | Com o HomeLab |
|---|---|
| Baixar, renomear e mover cada episódio. | Adicione a série uma vez; os próximos chegam sozinhos. |
| Caçar a legenda certa. | O Bazarr baixa em português do Brasil. |
| `192.168.x.x:7878` | `radarr.lab` |
| Ver algo de casa durante a viagem. | O Tailscale liga você à rede, sem abrir portas. |
| O servidor caiu e ninguém viu. | O alerta chega no Telegram. |

## O que ele faz

- **Mídia completa:** da busca à TV, com Prowlarr, Radarr, Sonarr, qBittorrent, Bazarr e Jellyfin.
- **Qualidade sob controle:** só 720p e 1080p, sem gravação de cinema, com limite de tamanho.
- **Endereços fáceis:** cada serviço tem um nome `.lab`, e o Pi-hole ainda bloqueia anúncios.
- **Marvin:** um assistente no Telegram que administra o servidor, responde e transcreve áudio.
- **Livros:** revisa e envia ao Kindle. A versão para usar sozinha é o [Librimend](https://github.com/LeonardoSteinke/librimend).
- **Cuida de si:** backup diário, métricas, registros e alertas.

### O caminho de um filme

```mermaid
flowchart LR
  A[Você escolhe] --> B[Radarr ou Sonarr]
  B --> C[Prowlarr procura] --> D[qBittorrent baixa]
  D --> E[Organiza em media/]
  E --> F[Bazarr põe a legenda]
  E --> G[Jellyfin] --> H[TV e celular]
  F --> G
```

## Escolha o que usar

| | Serviços | Precisa? |
|---|---|---|
| 🎬 **Mídia** | Jellyfin, qBittorrent, Prowlarr, Radarr, Sonarr e Bazarr | é o essencial |
| 🔗 **Endereços `.lab`** | Pi-hole e nginx | recomendado |
| 🧭 **Painéis** | Homarr e Portainer | opcional |
| 🧩 **Indexadores protegidos** | FlareSolverr | opcional |
| 🔐 **Acesso de fora** | Tailscale ou Cloudflare Tunnel | opcional |
| 📈 **Monitoramento** | Grafana, Prometheus, Loki e alertas ([guia](observability/README.md)) | opcional |
| 🤖 **Marvin** | bot do Telegram, roda fora do Docker ([guia](bot/README.md)) | opcional |
| 📚 **Livros** | Calibre-Web e revisão automática ([guia](livros/README.md)) | opcional |

Para fotos, uso o [Immich](https://immich.app), instalado à parte pelo guia oficial.

### Instalar

Precisa de Linux com Docker, Python 3 e `sudo`, de preferência numa máquina dedicada.

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git && cd homelab-stack
bash setup.sh
```

Você marca o que quer da lista acima, e o instalador faz o resto: cria as senhas, sobe os serviços e **liga um ao outro**, com legendas em português e as regras de qualidade prontas. No fim, falta criar a conta do Jellyfin e escolher os indexadores. O passo a passo está em [docs/INSTALACAO.md](docs/INSTALACAO.md).

## Documentação

| Guia | O que tem |
|---|---|
| [Instalação](docs/INSTALACAO.md) | do zero até o primeiro filme, e problemas comuns |
| [Uso](docs/USO.md) | o dia a dia de cada serviço |
| [Projetos](projects/README.md) | como publicar seus próprios aplicativos no mesmo servidor |
| [Manutenção](CLAUDE.md) | referência técnica, detalhes e armadilhas |

## Bom saber

- **Máquina simples basta.** O meu é um Mac mini de 2014 com Linux e 8 GB de memória. O Pi-hole usa a porta 53, então o instalador ajusta o DNS do sistema.
- **Direitos autorais.** As ferramentas são neutras. Baixe só o que você tem direito de baixar.
- **Senhas ficam fora do git.** O `.env`, as configurações, os filmes e os downloads são ignorados.
- **Rede.** As portas atendem toda a rede local. Não as exponha direto na internet.

## Contribuir

Achou um erro? Abra uma issue com o serviço, o que esperava e o trecho do log, sem senhas nem endereços.

## Apoiar

O HomeLab é gratuito. Se ele rendeu uma boa sessão de cinema, um café ajuda a mantê-lo:

<a href="https://buymeacoffee.com/leonardosteinke"><img src="https://img.shields.io/badge/Me%20pague%20um%20caf%C3%A9-ffdd00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Me pague um café"></a>

## Licença

[MIT](LICENSE). Cada serviço tem a própria licença.
