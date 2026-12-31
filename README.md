<p align="center"><img src="assets/logo.svg" alt="HomeLab: o seu próprio servidor em casa" width="640"></p>

<p align="center">
  <img src="https://img.shields.io/badge/docker-compose-1f3a3d" alt="Docker Compose">
  <img src="https://img.shields.io/badge/linux-x86--64-1f3a3d" alt="Linux x86-64">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-d9603b" alt="Licença MIT"></a>
  <a href="https://buymeacoffee.com/leonardosteinke"><img src="https://img.shields.io/badge/apoiar-um%20caf%C3%A9-ffdd00?logo=buymeacoffee&logoColor=black" alt="Apoiar com um café"></a>
  <a href="https://www.linkedin.com/in/leonardo-steinke/"><img src="https://img.shields.io/badge/LinkedIn-conectar-0a66c2" alt="Conectar no LinkedIn"></a>
</p>

Filmes num serviço, fotos em outro, livros em outro, e uma mensalidade para cada um. O HomeLab junta isso num computador seu, que pode ser aquele parado na gaveta: ele guarda, organiza, bloqueia anúncios, publica os seus projetos na internet e conversa com você pelo Telegram.

*Self-hosted home server with Docker Compose: media, photos, books, ad blocking, monitoring, your own apps and a Telegram assistant. Docs are in Portuguese.*

## Antes e depois

| Acontece | Com o HomeLab |
|---|---|
| Baixar, renomear e legendar cada episódio. | Adicione a série uma vez; os próximos chegam prontos. |
| Fotos presas na nuvem paga. | O celular copia para a sua casa, pelo Immich. |
| Livro com formatação quebrada no Kindle. | Mande ao bot: ele revisa e envia. |
| Anúncio em todo aparelho da casa. | O Pi-hole bloqueia para a rede inteira. |
| Pagar hospedagem para um projeto pequeno. | Ele roda aqui, com domínio e HTTPS. |
| `192.168.x.x:7878` | `radarr.lab`, em casa ou fora, pelo Tailscale. |
| O servidor caiu e ninguém viu. | O alerta chega no Telegram. |

## O que ele faz

- **🎬 Filmes e séries:** da busca à TV, com legenda em português e limite de qualidade e tamanho.
- **📷 Fotos:** cópia automática do celular, com álbuns e busca, pelo [Immich](https://immich.app).
- **📚 Livros:** biblioteca própria, revisão automática e envio ao Kindle. A versão para usar sozinha é o [Librimend](https://github.com/LeonardoSteinke/librimend).
- **🚀 Seus aplicativos:** um modelo pronto para pôr no ar os seus projetos. O [TimeTracker](https://github.com/LeonardoSteinke/timetracker) e o [Kazari](https://github.com/LeonardoSteinke/Kazari) rodam assim.
- **🌐 Rede:** nomes `.lab`, bloqueio de anúncios e acesso de fora sem abrir portas no roteador.
- **🤖 Marvin:** um assistente no Telegram que administra o servidor, responde e transcreve áudio.
- **🩺 Cuidados:** backup diário, métricas, registros e alertas.

### Um exemplo: o caminho de um filme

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

Nada é obrigatório: instale só fotos, só filmes ou tudo.

| | Serviços | |
|---|---|---|
| 🎬 **Filmes e séries** | Jellyfin, qBittorrent, Prowlarr, Radarr, Sonarr e Bazarr | já vem marcado |
| 📷 **Fotos** | Immich | o mais pesado: reserve uns 4 GB de memória |
| 📚 **Livros** | Calibre-Web ([guia](livros/README.md)) | revisão automática à parte, com o Codex |
| 🔗 **Endereços `.lab`** | Pi-hole e nginx | já vem marcado |
| 🧭 **Painéis** | Homarr e Portainer | |
| 🧩 **Indexadores protegidos** | FlareSolverr | só com filmes |
| 🔐 **Acesso de fora** | Tailscale ou Cloudflare Tunnel | |
| 📈 **Monitoramento** | Grafana, Prometheus, Loki e alertas ([guia](observability/README.md)) | precisa do bot do Telegram |
| 🤖 **Marvin** | bot do Telegram, roda fora do Docker ([guia](bot/README.md)) | precisa do Codex |
| 🚀 **Seus aplicativos** | qualquer um com Docker ([guia](projects/README.md)) | você acrescenta depois |

### Instalar

Precisa de Linux com Docker, Python 3 e `sudo`, de preferência numa máquina dedicada.

```bash
git clone https://github.com/LeonardoSteinke/homelab-stack.git && cd homelab-stack
bash setup.sh
```

Você marca o que quer, e o instalador faz o resto: cria as senhas, sobe os serviços e **liga um ao outro**, com legendas em português e as regras de qualidade prontas. No fim, ele lista o que falta, como criar as suas contas. O passo a passo está em [docs/INSTALACAO.md](docs/INSTALACAO.md).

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

O HomeLab é gratuito. Se ele aposentou uma mensalidade sua, um café ajuda a mantê-lo:

<a href="https://buymeacoffee.com/leonardosteinke"><img src="https://img.shields.io/badge/Me%20pague%20um%20caf%C3%A9-ffdd00?style=for-the-badge&logo=buymeacoffee&logoColor=black" alt="Me pague um café"></a>

## Contato

Feito por Leonardo Steinke. Vamos nos conectar no [LinkedIn](https://www.linkedin.com/in/leonardo-steinke/).

## Licença

[MIT](LICENSE). Cada serviço tem a própria licença.
