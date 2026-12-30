# Projetos Pessoais

Cada subdiretório aqui é um projeto independente rodando via Docker, exposto pelo nginx-proxy do homelab no domínio `seudominio.com.br`.

## Estrutura

```
projects/
  _template/          ← copiar isso pra cada novo projeto
  meu-projeto/        ← projeto real (conteúdo ignorado pelo git)
```

## Visibilidade: Tailscale-only vs. Público

Antes de subir um projeto, decidir em qual modo vai rodar:

### Tailscale-only (privado)
Acessível apenas conectado ao Tailscale (`100.64.0.10`). É o padrão atual — o nginx-proxy já escuta no IP do Tailscale.

- DNS Cloudflare: `A` record → `100.64.0.10`, **DNS only** (nuvem cinza)
- Nenhuma configuração extra necessária

### Público (internet)
Acessível por qualquer pessoa sem Tailscale. Usa o **Cloudflare Tunnel**. Neste
host ele roda como serviço `systemd`; alternativamente, configure
`CLOUDFLARE_TUNNEL_TOKEN` e suba o perfil Docker `cloudflare`.

- Não precisa mexer em port forwarding no roteador
- No Cloudflare Zero Trust → Tunnels: adicionar rota `subdominio.seudominio.com.br` → `http://localhost:<porta>`
- DNS é gerenciado automaticamente pelo Tunnel (registro fica com nuvem laranja)
- Considerar autenticação antes de expor (Cloudflare Access, ou login próprio da app)

### Tabela de projetos

| Projeto | Subdomínio | Visibilidade |
|---|---|---|
| Mockingbird | seudominio.com.br / api.seudominio.com.br | Tailscale-only |
| TimeTracker | timetracker.seudominio.com.br | Público (Cloudflare Tunnel) |
| Kazari | kazari.seudominio.com.br | Público (Tunnel, código de cadastro e login) |
| Immich | immich.lab (porta 2283) | LAN/Tailscale |
| Calibre-Web (livros) | livros.lab (porta 8083) | LAN/Tailscale |

---

## Adicionar um novo projeto

```bash
# 1. Clonar ou copiar
cd projects/
git clone https://github.com/voce/repo meu-projeto
# ou: cp -r _template meu-projeto

# 2. Configurar
cd meu-projeto
cp .env.example .env   # preencher variáveis
# editar docker-compose.yml conforme necessário

# 3. Subir o container
docker compose up -d

# 4. Adicionar rota no nginx
#    Copiar o bloco de nginx.conf.snippet para:
#    config/nginx-proxy/conf.d/projects.conf
#    (ajustar subdomain e porta)

# 5. Recarregar nginx
docker compose restart nginx-proxy

# 6. DNS (Cloudflare)
#    Tailscale-only: A record → 100.64.0.10, DNS only (nuvem cinza)
#    Público: configurar rota no Cloudflare Tunnel
```

## Rede Docker

Todos os projetos usam a rede externa `media_server_media_net` — assim o nginx-proxy já existente consegue rotear para eles. O container não precisa expor portas no host, apenas fazer `expose` da porta interna.

## Arquivo nginx

As rotas dos projetos ficam em `config/nginx-proxy/conf.d/projects.conf` (versionado separado do `default.conf` do homelab).
