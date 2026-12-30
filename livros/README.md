# Livros: Calibre-Web e Kindle

Biblioteca de e-books com envio ao Kindle por e-mail. Roda em um contêiner só (`calibre_web`), sem banco separado.

- **Acesso:** http://livros.lab (Tailscale) ou `http://<IP-LAN>:8083`. Não está exposto na internet.
- **Programa:** Calibre-Web Automated, versão fixada em 4.0.8. A 5.x reescreveu o app: fazer backup e ler as notas antes de migrar.

## Arquivos

| Caminho | O que é |
|---|---|
| `projects/calibre/docker-compose.yml` | Definição do contêiner (fora do Git; cópia no fim desta página) |
| `projects/calibre/.env` | `CWA_ADMIN_PASSWORD`, usada pelo Marvin para entrar no site |
| `projects/calibre/data/library` | Livros e catálogo (`metadata.db`) |
| `projects/calibre/data/config` | Usuários, e-mail e ajustes |
| `projects/calibre/data/ingest` | Entrada: o arquivo é importado e **apagado** |
| `livros/revisar.py`, `livros/COMO_REVISAR.md` | Ferramenta e roteiro para padronizar livros novos |

## Uso

1. Adicionar o livro pelo site, pelo Marvin (documento de até 20 MB) ou copiando para `data/ingest`.
2. Revisar, se necessário, seguindo [`COMO_REVISAR.md`](COMO_REVISAR.md).
3. Tocar em **Enviar ao Kindle** no Marvin ou enviar pela página do livro.

Preferir EPUB: o Send to Kindle não aceita MOBI. A cópia que já está no Kindle não se atualiza; excluir e reenviar.

Marvin: `/livros on`, `/livros off`, `/livros status`. Desligado com `off`, continua desligado depois de reiniciar o servidor.

## Configuração do envio

- **E-mail de saída:** `/admin/mailsettings` no site. Gmail exige senha de app, não a senha normal.
- **E-mail do Kindle:** no perfil do usuário admin.
- **Amazon:** o Gmail usado no envio precisa estar na lista de remetentes aprovados, em "Gerencie seu conteúdo e dispositivos" → Preferências → Documentos pessoais.
- **Trocou a senha do admin no site?** Atualizar `CWA_ADMIN_PASSWORD` em `projects/calibre/.env`, senão o botão do Marvin para de funcionar.
- **Busca automática de metadados:** desligada, porque já trocou os dados de livros pelos de outros.

## Consumo

Medido em 2026-12-29: cerca de 220 MB de memória parado (limite de 1,5 GB) e CPU perto de zero. A imagem ocupa 2,4 GB e os dados, 122 MB com 35 livros.

## Backup e restauração

O `backup.sh` diário (04:00) copia `.env`, `docker-compose.yml` e `data`. Ele fica no mesmo disco: copiar para fora protege contra falha do disco.

Para restaurar: parar o contêiner, guardar a pasta `data` atual com outro nome, copiar a `data` do backup para `projects/calibre/` e ligar de novo.

## Problemas comuns

| Sintoma | O que verificar |
|---|---|
| `livros.lab` responde 502 | Biblioteca desligada ou iniciando: `/livros status` |
| Livro não aparece após enviar | `docker logs calibre_web`; o arquivo pode ter DRM ou estar corrompido |
| "O Calibre-Web recusou o login" | Senha do `.env` diferente da senha do site |
| E-mail saiu, mas não chegou ao Kindle | Remetente não aprovado na Amazon ou endereço do Kindle errado |

## Cópia do docker-compose.yml

```yaml
# Biblioteca de livros + Send to Kindle (Calibre-Web Automated).
# Acesso: http://livros.lab (nginx-proxy) ou http://<IP-LAN>:8083. Sem exposição pública.
# Versão fixada: a 5.x reescreveu o app; ler as notas e fazer backup antes de migrar.
# data/ entra no backup diário (backup.sh). Arquivos em data/ingest são APAGADOS após importar.

name: calibre

services:
  calibre-web:
    container_name: calibre_web
    image: crocodilestick/calibre-web-automated:v4.0.8
    environment:
      PUID: 1000
      PGID: 1000
      TZ: America/Sao_Paulo
      NETWORK_SHARE_MODE: "false"
    volumes:
      - ./data/config:/config
      - ./data/library:/calibre-library
      - ./data/ingest:/cwa-book-ingest
    ports:
      - "0.0.0.0:8083:8083"
    restart: unless-stopped
    mem_limit: 1536m
    cpus: 2
    networks: [proxy_net]

networks:
  proxy_net:
    external: true
    name: media_server_media_net
```
