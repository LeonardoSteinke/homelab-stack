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
| `projects/calibre/data/revisao` | Originais dos livros revisados (60 dias), dúvidas e pedidos em aberto |
| `livros/auto.py`, `livros/livros-revisao.service` | Revisão automática (roda no servidor, fora do Docker) |
| `livros/revisar.py`, `livros/COMO_REVISAR.md` | Ferramenta e roteiro para padronizar livros novos |

## Uso

1. Adicionar o livro pelo site, pelo Marvin (documento de até 20 MB) ou copiando para `data/ingest`.
2. Esperar o aviso do Marvin: a revisão automática começa sozinha, seja qual for a forma de envio. Responder às dúvidas, se houver.
3. Tocar em **Enviar ao Kindle** no Marvin ou enviar pela página do livro.

Preferir EPUB: o Send to Kindle não aceita MOBI. A cópia que já está no Kindle não se atualiza; excluir e reenviar.

Marvin: `/livros on`, `/livros off`, `/livros status`. Desligado com `off`, continua desligado depois de reiniciar o servidor.

## Revisão automática

O serviço `livros-revisao` (systemd de usuário) procura livros novos a cada 20 segundos.

1. Guarda o original e corrige o que não tem dúvida: travessões, "á" por "à", etiquetas, sumário, páginas de sites conhecidos.
2. Manda ao Codex os trechos suspeitos, o começo do livro e uma amostra das falas. Ele decide palavras partidas, falas entre aspas, título, autor, série e categorias.
3. Confere cada decisão. Unir ou separar palavras não pode mudar nenhuma letra; editora e ISBN precisam estar no próprio livro.
4. Confere o livro pronto: nenhum texto perdido, páginas e links válidos, conversão de teste para Kindle. Se algo falhar, o livro não é alterado.
5. Grava no Calibre com o site no ar e avisa no Telegram: o que corrigiu, o que conferiu e as pendências.

**Dúvidas** chegam em mensagens separadas (até 10 por livro), com **Aplicar** e **Deixar como está**. Para outra resposta, responder à mensagem com o texto certo; para série, nome e número (`Nárnia 3`). **Desfazer** volta ao arquivo e aos dados originais, inclusive sobre mudanças feitas depois pelo site.

Limites: só EPUB; não divide coletâneas nem conserta capítulo repetido (avisa); índice em níveis é mantido como veio; palavra lida errado que pareça normal pode passar. Os trechos vão para a OpenAI pela conta do Codex. Sem Codex ou sem cota, faz só a parte mecânica e oferece **Revisar de novo**.

```bash
systemctl --user status livros-revisao        # estado
journalctl --user -u livros-revisao -f        # logs
systemctl --user restart livros-revisao       # aplicar mudança em auto.py ou revisar.py
python3 livros/testes.py                      # testes
python3 livros/auto.py simular A.epub B.epub  # experimentar sem tocar no Calibre
```

Instalar do zero: `python3 livros/auto.py marcar` (ignora os livros atuais), copiar `livros/livros-revisao.service` para `~/.config/systemd/user/` e `systemctl --user enable --now livros-revisao`.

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
| Livro novo não foi revisado | `/livros status`; depois o log de `livros-revisao` |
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
