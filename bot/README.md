# Marvin — bot do homelab no Telegram

Assistente pessoal do homelab. Roteia mensagens entre um modelo local rápido
(Ollama) e o **Claude Code CLI**, transcreve áudios (Whisper) e expõe comandos de
manutenção. Roda como **serviço systemd de usuário no host** (não em Docker).

> Documentação canônica e detalhada: seção **"Telegram bot (Marvin)"** no
> `../CLAUDE.md` (é o arquivo que o próprio Claude lê ao se auto-manter).

## Arquivos

| Arquivo | Papel |
|---|---|
| `bot.py` | bot inteiro, num arquivo só |
| `requirements.txt` | python-telegram-bot, httpx, faster-whisper, requests |
| `install-host.sh` | instalador: Node 20, ffmpeg, Claude CLI, venv, unit systemd |
| `Dockerfile` | alternativa **não usada** (o deploy real é no host) |
| `venv/` | virtualenv que o serviço executa |

Estado em runtime fica na **raiz do projeto** (`../`), tudo automático:
`.env`, `.claude_bot_sessions.json` (sessão Claude por usuário),
`.ollama_history.json` (memória do modelo local por usuário).

Unit do systemd: `~/.config/systemd/user/telegram-bot.service`.

## Operação

```bash
journalctl --user -u telegram-bot -f      # logs ao vivo (mostra as decisões de roteamento)
systemctl --user restart telegram-bot     # aplica mudanças no bot.py
systemctl --user status telegram-bot      # saúde
```

`Restart=on-failure` a cada 10s: erro de sintaxe no `bot.py` faz o serviço
entrar em crash-loop. **Sempre confira o log depois de reiniciar.**

## Aplicar mudanças

1. Edita `bot.py`.
2. `systemctl --user restart telegram-bot` — ou `/reboot` pelo Telegram (master).
3. Confere o log e manda uma mensagem de teste. Sem resposta = a edição quebrou o
   startup; ver `journalctl` e reverter.

## Config (`.env` vs unit)

O serviço carrega o `.env`, e as linhas `Environment=` do unit sobrescrevem. O
unit fixa só infra não-tunável: `OLLAMA_URL`, `WORKSPACE` e `LD_LIBRARY_PATH`
(libs CUDA do Whisper). **`OLLAMA_MODEL` mora só no `.env`** (fonte única) —
editar + restart troca o modelo local (não há comando de runtime pra ele).
`GUEST_MODEL` (modelo Claude dos convidados) também fica no `.env`, mas o `/model`
troca em runtime e persiste a linha sozinho.

## Dependências no host

`claude` CLI (npm global), Ollama em `localhost:11434`, ffmpeg, e as libs CUDA do
venv (Whisper na GPU, com fallback automático até CPU).

## Tiers e comandos

- **Master** (`TELEGRAM_USER_ID`): tudo; Claude Code com acesso total.
- **Convidado** (`TELEGRAM_GUEST_IDS`): só Claude Sonnet + web; sem
  filesystem/shell; toda mensagem é encaminhada ao master.
- **Desconhecido**: só `/id`.

Liberar convidado: ele manda `/id`, te passa o número, você roda `/allow <id>`
(vale na hora e salva no `.env`). Remover: `/deny <id>` (tira o acesso na hora,
apaga o contexto dele e atualiza o `.env`). Comandos master: `/status`,
`/logs <svc>`, `/restart <svc>`, `/model`, `/info`, `/reset`, `/allow <id>`,
`/deny <id>`, `/banco [on|off|status]`, `/rede`, `/reboot`.

`/model haiku|sonnet|opus` troca o modelo Claude **dos convidados** (salvo em
`GUEST_MODEL` no `.env`); o master sempre usa o padrão do CLI. `/info` mostra
detalhes do bot (modelos, acessos, uptime, sessões, device do Whisper).

Resposta marcada por emoji de quem respondeu: **👾 = Claude**, **⚡️ = modelo
local** (não cita o nome do modelo).

**Personalidade:** o Marvin tem persona fixa (o androide paranoico do *Guia do
Mochileiro* — genial, seco, pessimista, sarcástico mas sempre prestativo), em
`MARVIN_IDENTITY` no `bot.py`, injetada como system prompt nos dois caminhos
(Claude e Ollama). Para mudar o tom, edite essa constante.

## Roteamento (resumido)

1. Mensagem com "claude" → força Claude CLI.
2. Senão o modelo local classifica TASK (sistema/internet em tempo real) → Claude,
   ou CHAT (conhecimento/conversa) → responde local.
3. Se a resposta local "não souber" (`_CANNOT_MARKERS`) → escala pro Claude.

## Instalação do zero

```bash
bash install-host.sh        # instala deps + cria e habilita o serviço
systemctl --user start telegram-bot
```
