# Projetos Pessoais

Cada subdiretório aqui é um projeto independente rodando via Docker, exposto pelo nginx-proxy do homelab no seu domínio.

## Estrutura

```
projects/
  _template/          ← copiar isso pra cada novo projeto
  meu-projeto/        ← projeto real (conteúdo ignorado pelo git)
```

## Visibilidade: Tailscale-only vs. Público

Antes de subir um projeto, decidir em qual modo vai rodar:

### Tailscale-only (privado)
Acessível apenas conectado ao Tailscale (`tailscale ip -4` mostra o IP). É o padrão atual — o nginx-proxy já escuta no IP do Tailscale.

- DNS Cloudflare: `A` record → IP do Tailscale, **DNS only** (nuvem cinza)
- Nenhuma configuração extra necessária

### Público (internet)
Acessível por qualquer pessoa sem Tailscale. Usa o **Cloudflare Tunnel**. Neste
host ele roda como serviço `systemd`; alternativamente, configure
`CLOUDFLARE_TUNNEL_TOKEN` e suba o perfil Docker `cloudflare`.

- Não precisa mexer em port forwarding no roteador
- No Cloudflare Zero Trust → Tunnels: adicionar rota `subdominio.seudominio.com.br` → `http://localhost:<porta>`
- DNS é gerenciado automaticamente pelo Tunnel (registro fica com nuvem laranja)
- Considerar autenticação antes de expor (Cloudflare Access, ou login próprio da app)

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
#    Tailscale-only: A record → IP do Tailscale, DNS only (nuvem cinza)
#    Público: configurar rota no Cloudflare Tunnel
```

## No Marvin

Para o bot ligar, parar e mostrar o estado do projeto, copie `projetos.exemplo.json` para `projetos.json`, preencha e rode `systemctl --user restart telegram-bot`.

## Rede Docker

Todos os projetos usam a rede externa `<pasta>_media_net` (o nome da pasta do homelab, sem maiúsculas, seguido de `_media_net`; confira com `docker network ls`) — assim o nginx-proxy já existente consegue rotear para eles. O container não precisa expor portas no host, apenas fazer `expose` da porta interna.

## Arquivo nginx

As rotas dos projetos ficam em `config/nginx-proxy/conf.d/projects.conf` (arquivo local, fora do git, porque tem os seus endereços).
