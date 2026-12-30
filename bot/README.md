# Marvin — bot privado do homelab

Assistente do Telegram para um único administrador. Responde pelo Codex CLI com
modelo GPT-6 Luna em sandbox somente leitura e transcreve áudios com Whisper.
Roda como serviço systemd de usuário no host.

## Operação

```bash
journalctl --user -u telegram-bot -f
systemctl --user restart telegram-bot
systemctl --user status telegram-bot
```

## Acesso e limites

`TELEGRAM_USER_ID` aceita exatamente um ID Telegram numérico positivo. Valor vazio,
inválido ou com múltiplos IDs fecha o acesso. Um filtro global (`gate`) descarta em
silêncio tudo que não vier do administrador no chat privado com o bot: terceiros, grupos
e canais não recebem resposta nem menu de comandos (só um aviso no log, uma vez por
hora por ID). O bot recebe apenas mensagens novas (`allowed_updates=[message]`).

As mensagens passam pelo Codex CLI com modelo `gpt-6-luna`, sessão efêmera,
sandbox `read-only`, raciocínio baixo, timeout padrão de 180 segundos e intervalo
mínimo de 15 segundos entre chamadas. Ações de manutenção continuam disponíveis
somente como comandos predefinidos, protegidos pelo ID autorizado.

## Comandos

`/status`, `/ip` (IP local do servidor), `/logs <serviço>`, `/restart <serviço>`, `/banco [on|off|status]`,
`/links`, `/projects`, `/scan`, `/legendas`, `/rede`, `/info`, `/desktop [on|off|status]`, `/livros [on|off|status]`,
`/reboot`, `/id`, `/help` e `/ajuda`.

`/desktop` liga/desliga a interface gráfica (GDM) do servidor, que inicia em modo texto
(`multi-user.target`). Usa `sudo -n`, liberado por `/etc/sudoers.d/marvin-desktop`
apenas para `systemctl start gdm` e `systemctl stop gdm`.

## Configuração

O serviço carrega variáveis do `.env`; veja `../.env.example`. Instalação das
dependências e criação do serviço:

```bash
bash install-host.sh
systemctl --user start telegram-bot
```

O Codex CLI precisa estar autenticado como o usuário do serviço em
`~/.local/bin/codex`. O Whisper usa o modelo local indicado em `WHISPER_MODEL`.
