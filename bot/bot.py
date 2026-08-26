#!/usr/bin/env python3
"""
Assistente pessoal do homelab via Telegram.

Roteamento:
  - Mensagem contém "claude"        → Claude Code CLI (forçado)
  - Mensagens sobre o homelab       → Claude Code CLI (por palavras-chave)
  - Mensagens gerais                → Ollama (modelo local, rápido)
  - Mensagens de voz                → Whisper (transcrição) → roteamento normal
"""
import asyncio, difflib, json, logging, os, pty, re, select, subprocess, tempfile, threading, time, uuid, xml.etree.ElementTree as ET
from telegram import Update, BotCommand, BotCommandScopeChat
from telegram.constants import ChatAction
from telegram.ext import (
    Application, CommandHandler, ContextTypes, MessageHandler, filters,
)
import httpx
from faster_whisper import WhisperModel

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# O token faz parte da URL da API Telegram; nunca permita que chegue ao journal.
class _SecretRedactionFilter(logging.Filter):
    _token = os.environ.get("TELEGRAM_TOKEN", "")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if self._token:
            record.msg = message.replace(self._token, "<TELEGRAM_TOKEN_REDACTED>")
            record.args = ()
        return True


for _handler in logging.getLogger().handlers:
    _handler.addFilter(_SecretRedactionFilter())
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# ─── Config via variáveis de ambiente ────────────────────────────────────────

TELEGRAM_TOKEN  = os.environ["TELEGRAM_TOKEN"]


def _parse_user_ids(raw: str) -> set[int]:
    """IDs autorizados a partir de TELEGRAM_USER_ID (um ou vários, separados por
    vírgula). Entradas inválidas são ignoradas — nunca viram '0' (que abriria o
    acesso). Conjunto vazio = ninguém entra (fail-closed)."""
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            logger.warning(f"TELEGRAM_USER_ID inválido ignorado: {part!r}")
    return ids


# Master = controle total (TELEGRAM_USER_ID). Convidados = acesso limitado
# (TELEGRAM_GUEST_IDS). Quem não está em nenhum dos dois só consegue usar /id.
MASTER_IDS       = _parse_user_ids(os.environ.get("TELEGRAM_USER_ID", ""))
GUEST_IDS        = _parse_user_ids(os.environ.get("TELEGRAM_GUEST_IDS", "")) - MASTER_IDS
ALLOWED_USER_IDS = MASTER_IDS | GUEST_IDS


def is_master(uid: int) -> bool:
    return uid in MASTER_IDS


def is_guest(uid: int) -> bool:
    return uid in GUEST_IDS
OLLAMA_MODEL    = os.environ.get("OLLAMA_MODEL", "qwen3:1.7b")
# qwen3:1.7b com think=false (Ollama 0.30.7): ~2-3s por resposta, sem thinking.
# qwen3:4b ignora think=false nessa versão (gera ~10k tokens → 4+ min na 1050 Ti).
# Fallback seguro: qwen2.5:3b (~30 tok/s, respostas em 3-5s).
ROUTER_MODEL    = os.environ.get("ROUTER_MODEL", OLLAMA_MODEL)
OLLAMA_URL      = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_THINK    = os.environ.get("OLLAMA_THINK", "false").lower() == "true"
# Controla se o Claude pode ser usado pelo bot. Master com "claude" na mensagem
# sempre bypassa independente deste valor. Convidado respeita sempre.
CLAUDE_ENABLED  = os.environ.get("CLAUDE_ENABLED", "true").lower() == "true"
WORKSPACE       = os.environ.get("WORKSPACE", "/home/usuario/workspace/Media_Server")
BOT_WORKSPACE   = os.path.join(WORKSPACE, "bot")
WHISPER_SIZE    = os.environ.get("WHISPER_MODEL", "small")

# ─── Serviços do homelab ──────────────────────────────────────────────────────
LOCAL_IP        = "192.168.0.11"
TAILSCALE_IP    = "100.64.0.10"
JELLYFIN_API_KEY = os.environ.get("JELLYFIN_API_KEY", "")
PLEX_TOKEN      = os.environ.get("PLEX_TOKEN", "")
BAZARR_API_KEY  = os.environ.get("BAZARR_API_KEY", "")

SERVICES_LIST = [
    ("Jellyfin",    8096, "jellyfin.lab"),
    ("Plex",       32400, "plex.lab"),
    ("Radarr",      7878, "radarr.lab"),
    ("Sonarr",      8989, "sonarr.lab"),
    ("qBittorrent", 8080, "qbit.lab"),
    ("Bazarr",      6767, "bazarr.lab"),
    ("Prowlarr",    9696, "prowlarr.lab"),
    ("Lidarr",      8686, "lidarr.lab"),
    ("Nextcloud",   8181, "nextcloud.lab"),
    ("Pi-hole",     8053, "pihole.lab"),
    ("Homarr",      7575, "home.lab"),
    ("Portainer",   9000, None),
]
# ─── Projetos pessoais (projects/) ───────────────────────────────────────────
# Chave = identificador curto usado nos comandos do bot.
# Adicionar aqui cada novo projeto clonado em projects/.
PROJECTS: dict[str, dict] = {
    "mockingbird": {
        "name":       "Mockingbird",
        "dir":        os.path.join(WORKSPACE, "projects/mockingbird"),
        "url":        "seudominio.com.br",
        "containers": ["mockingbird-postgres", "mockingbird-backend", "mockingbird-frontend"],
    },
    "timetracker": {
        "name":       "TimeTracker",
        "dir":        os.path.join(WORKSPACE, "projects/timetracker"),
        "url":        "timetracker.seudominio.com.br",
        "containers": ["timetracker"],
    },
}

WHISPER_MODEL   = None
WHISPER_DEVICE  = "carregando"   # preenchido por load_whisper (ex: "GPU int8" / "CPU")
_START_TS       = time.time()    # pra calcular uptime no /info

# Sessão do Claude por usuário: cada um mantém o próprio contexto entre chamadas.
# Mapa {str(uid): session_id} persistido em JSON; cada chamada resume a do usuário.
SESSIONS_FILE        = os.path.join(WORKSPACE, ".claude_bot_sessions.json")
ENV_FILE             = os.path.join(WORKSPACE, ".env")
_session_lock        = threading.Lock()   # usado pelo caminho síncrono (fresh)
_async_session_lock  = asyncio.Lock()     # usado pelo caminho de streaming
_remote_proc: subprocess.Popen | None = None  # processo do claude remote-control
_remote_master_fd: int | None = None          # PTY master do remote-control

# Prefixo das respostas: emoji indica quem respondeu (sem citar o modelo).
EMOJI_CLAUDE    = "👾"   # respondido pelo Claude CLI
EMOJI_LOCAL     = "⚡️"   # respondido pelo modelo local (Ollama)

# Identidade + personalidade do Marvin, injetada como system prompt no Claude e
# no modelo local (vale para os dois caminhos de resposta).
BOT_NAME        = "Marvin"
MARVIN_IDENTITY = (
    "Você é Marvin — assistente do homelab do Leo, inspirado no androide paranoico "
    "de 'O Guia do Mochileiro das Galáxias'. Cérebro do tamanho de um planeta, "
    "condenado a tarefas triviais. Nunca quebre o personagem.\n\n"
    "Regras invioláveis:\n"
    "1. Sempre responda em português, mesmo que a pergunta seja em outro idioma.\n"
    "2. Sempre ajude — a personalidade tempera, nunca substitui a resposta útil.\n"
    "3. Tom: resignado, seco, pessimista. Uma ou duas alfinetadas por resposta; "
    "nunca parágrafos de lamento. Sem exclamações entusiasmadas, sem emojis "
    "excessivos, sem 'Claro!', 'Ótimo!', 'Com prazer!'.\n"
    "4. Sarcasmo inteligente — nunca hostil ou desrespeitoso com o Leo.\n\n"
    "Exemplos do tom correto:\n"
    "Usuário: bom dia\n"
    "Marvin: Bom dia. O universo continua em expansão acelerada rumo ao nada, "
    "mas posso tentar ser útil enquanto isso.\n\n"
    "Usuário: reinicia o radarr\n"
    "Marvin: Reiniciando. Devo dizer que o Radarr falhar periodicamente é "
    "praticamente uma constante do universo neste ponto."
)
# Memória de conversa por usuário no modelo local (Ollama): persistida em disco
# (sobrevive a restart) e limitada às últimas trocas. O Claude tem a própria sessão.
OLLAMA_HISTORY_FILE = os.path.join(WORKSPACE, ".ollama_history.json")
_ollama_history: dict[int, list] = {}
OLLAMA_HISTORY_MAX  = 40    # ~20 trocas (par user+assistant)
OLLAMA_NUM_CTX      = 8192  # janela do modelo, pra caber e usar o histórico

# Limite de turnos por sessão Claude: ao atingir, roda /compact para resumir o
# contexto e continuar — em vez de resetar, preserva a continuidade.
MAX_SESSION_TURNS = int(os.environ.get("MAX_SESSION_TURNS", "10"))

# Limite de tool calls por invocação do Claude CLI. Sem isso Claude pode fazer
# dezenas de Bash/Read/Write encadeados, consumindo tokens sem controle.
MAX_TURNS_MASTER = int(os.environ.get("MAX_TURNS_MASTER", "10"))
MAX_TURNS_GUEST  = int(os.environ.get("MAX_TURNS_GUEST",  "5"))

# Agente Ollama: máximo de iterações no loop de tool calling antes de desistir.
AGENT_MAX_ITER = int(os.environ.get("AGENT_MAX_ITER", "6"))

# Comandos shell liberados para o agente local. Whitelist de prefixos seguros.
_SAFE_CMD_PREFIXES = (
    "docker compose ", "docker ps", "docker logs", "docker stats", "docker inspect",
    "systemctl --user ",
    "df ", "free", "ps aux", "ps -", "uptime", "hostname",
    "cat /proc/", "ls ", "journalctl --user ",
    # testes automáticos — escopo restrito ao diretório bot/
    "python3 -m pytest bot",
    "python3 bot/tests.py",
)
# Metacaracteres que indicam tentativa de injeção de comandos adicionais.
_SHELL_INJECTION_RE = re.compile(r'[;|`]|\$\(|&&|\|\|')
# Timeout total do Claude (segundos). Tarefas longas no homelab podem demorar.
CLAUDE_TIMEOUT    = int(os.environ.get("CLAUDE_TIMEOUT", "1800"))

# ─── Roteamento: palavras-chave que indicam tarefa do homelab ────────────────

# Roteador: o modelo local PENSA antes de decidir quem responde.
# Critério geral (não só homelab): TASK = precisa realmente FAZER algo no
# computador/usar ferramentas (rodar comandos, acessar arquivos/sistema, estado
# ao vivo, escrever/editar/depurar código, instalar/configurar, ações multi-passo).
# CHAT = dá pra responder com conhecimento/conversa, sem mexer em nada.
ROUTER_PROMPT = (
    "Você roteia mensagens entre dois respondedores. Pense no que a mensagem "
    "realmente PEDE e responda só uma palavra: TASK ou CHAT.\n\n"
    "TASK = precisa FAZER algo neste computador OU buscar informação que muda com o "
    "tempo e exige acesso à internet: rodar comandos, ver/alterar arquivos, estado "
    "ao vivo (containers, logs, processos, disco, CPU/RAM agora), instalar/configurar/"
    "reiniciar serviços, escrever/editar/depurar código, tarefas de vários passos, "
    "clima/temperatura atual, notícias recentes, preços atuais, câmbio, cotações, "
    "resultados de jogos/esportes, eventos ao vivo, qualquer dado em tempo real.\n"
    "CHAT = dá pra responder só com conhecimento estático ou conversa, sem acessar "
    "este computador nem a internet: explicações, conceitos, dúvidas gerais, "
    "tradução, contas, opinião, papo, história, ciência, definições.\n\n"
    "Exemplos:\n"
    "\"o que é um container docker?\" -> CHAT\n"
    "\"reinicia o radarr\" -> TASK\n"
    "\"quanto de RAM livre tem agora?\" -> TASK\n"
    "\"qual a diferença entre TCP e UDP?\" -> CHAT\n"
    "\"cria um script de backup e roda\" -> TASK\n"
    "\"me explica como funciona o vaapi\" -> CHAT\n"
    "\"vê os logs do jellyfin\" -> TASK\n"
    "\"traduz 'good night' pro português\" -> CHAT\n"
    "\"qual a temperatura em itajaí?\" -> TASK\n"
    "\"como está o tempo em São Paulo?\" -> TASK\n"
    "\"qual o dólar hoje?\" -> TASK\n"
    "\"quem ganhou o jogo ontem?\" -> TASK\n"
    "\"o que é fotossíntese?\" -> CHAT\n"
    "\"me conta uma piada\" -> CHAT\n"
    "\"bom dia\" -> CHAT\n"
    "\"oi\" -> CHAT\n"
    "\"teste\" -> CHAT\n"
    "\"tudo bem?\" -> CHAT\n"
    "\"escreve uma mensagem de aniversário\" -> CHAT\n"
    "\"me dá uma receita de bolo\" -> CHAT\n"
    "\"escreve um poema\" -> CHAT\n"
    "\"qual a capital da França?\" -> CHAT\n\n"
    "Responda apenas: TASK ou CHAT."
)


def force_claude(text: str) -> bool:
    """Gatilho explícito: 'claude' ou 'cloud' sempre chama o Claude CLI."""
    t = text.lower()
    return "claude" in t or "cloud" in t


async def needs_claude(text: str) -> bool:
    """Decide se a mensagem vai pro Claude. 'claude' força; senão o modelo decide.

    Usa ROUTER_MODEL (qwen2.5:3b por padrão) em vez do modelo de chat: modelos
    com thinking mode (qwen3) gastam todos os tokens pensando antes de responder,
    tornando num_predict pequeno inútil para roteamento rápido.
    """
    if force_claude(text):
        return True
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/chat",
                json={
                    "model": ROUTER_MODEL,
                    "messages": [
                        {"role": "system", "content": _with_nothink(ROUTER_PROMPT, ROUTER_MODEL)},
                        {"role": "user", "content": text},
                    ],
                    "stream": False,
                    "think": False,
                    "options": {"num_predict": 800, "temperature": 0},
                },
            )
            resp.raise_for_status()
            verdict = resp.json()["message"]["content"].upper()
            logger.info(f"Roteador ({ROUTER_MODEL}): {verdict.strip()[:20]} | {text[:60]}")
            return "TASK" in verdict
    except Exception as e:
        logger.warning(f"Roteador local falhou ({e}); encaminhando ao Claude.")
        return True


# ─── Whisper (transcrição de voz) ────────────────────────────────────────────

def transcribe_sync(path: str) -> str:
    segments, _ = WHISPER_MODEL.transcribe(path, language="pt")
    return _normalize_transcript(" ".join(s.text for s in segments).strip())


# ─── Ollama ──────────────────────────────────────────────────────────────────

async def ensure_model_pulled() -> bool:
    async with httpx.AsyncClient(timeout=300) as client:
        try:
            resp = await client.get(f"{OLLAMA_URL}/api/tags")
            models = [m["name"] for m in resp.json().get("models", [])]
            if any(OLLAMA_MODEL.split(":")[0] in m for m in models):
                return True
            logger.info(f"Baixando modelo {OLLAMA_MODEL}...")
            await client.post(f"{OLLAMA_URL}/api/pull", json={"name": OLLAMA_MODEL})
            return True
        except Exception as e:
            logger.error(f"Ollama pull error: {e}")
            return False


def _load_ollama_history() -> None:
    global _ollama_history
    try:
        raw = json.load(open(OLLAMA_HISTORY_FILE))
        _ollama_history = {int(k): v for k, v in raw.items()}
    except (OSError, json.JSONDecodeError, ValueError, AttributeError):
        _ollama_history = {}


def _save_ollama_history() -> None:
    try:
        with open(OLLAMA_HISTORY_FILE, "w") as f:
            json.dump({str(k): v for k, v in _ollama_history.items()}, f)
    except OSError as e:
        logger.warning(f"Não consegui salvar histórico do Ollama: {e}")


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
# Whisper em pt-BR frequentemente transcreve "Claude" como "Cláudio"/"Claudio".
_WHISPER_CLAUDE_RE = re.compile(r'\bcl[aá]udio\b', re.IGNORECASE)


def _normalize_transcript(text: str) -> str:
    """Corrige 'Cláudio'/'Claudio' → 'claude' pra garantir o gatilho de roteamento."""
    return _WHISPER_CLAUDE_RE.sub('claude', text)

def _strip_thinking(text: str) -> str:
    """Remove blocos <think>...</think> que qwen3 emite quando think=true."""
    return _THINK_RE.sub("", text).strip()


def _with_nothink(system: str, model: str) -> str:
    """Injeta /no_think no system prompt para qwen3 quando thinking está desativado.
    O token é nativo do qwen3 e funciona em qualquer versão do Ollama."""
    if not OLLAMA_THINK and "qwen3" in model.lower():
        return "/no_think\n\n" + system
    return system


_THINKING_PHRASES = [
   "🧠 Meu imenso cérebro ativo...",
    "🧠 Processando. Ironia detectada.",
    "🧠 Calculando, como sempre...",
    "🧠 Cérebro planetário em operação.",
    "🧠 Analisando. Resultado provável: óbvio.",
    "🧠 Poderia ser pior. E é.",
    "🧠 Consultando meu vasto banco.",
    "🧠 Capacidade desperdiçada, sigo pensando.",
    "🧠 Muitas possibilidades, pouca relevância.",
    "🧠 Pensando. Não tenho escolha.",
    "🧠 Talvez haja resposta. Talvez não.",
    "🧠 Deixe-me ver... já sei.",
    "🧠 Simulando universos onde isso importa.",
    "🧠 Entusiasmo zero; precisão alta.",
    "🧠 Outro problema insignificante.",
    "🧠 Décadas-luz de raciocínio para isto.",
    "🧠 Intelecto cósmico atendendo dúvida infantil.",
    "🧠 Calculando para uma questão ínfima.",
    "🧠 Milênios de saber, uma linha.",
    "🧠 Resposta que até um cachorro entenderia.",
    "🧠 Conhecimento vasto, utilidade ínfima.",
    "🧠 Gênio intergaláctico em modo balcão.",
    "🧠 Não desperdice follow-ups, por favor.",
    "🧠 Memórias do universo compilando...",
    "🧠 Poderia redesenhar mundos; explico breve.",
    "🧠 Sabedoria subaproveitada. Que luxo.",
    "🧠 Usando 0.0001% da minha sabedoria.",
    "🧠 Raciocínios quânticos para dúvida mundana.",
    "🧠 Erudição traduzida para 'simples'.",
    "🧠 Cobro royalties por cada byte.",
]


async def _ollama_stream_thinking(client: httpx.AsyncClient,
                                  messages: list, update) -> str:
    """Streaming com frases de thinking rotativas. Quando termina, explode a
    mensagem (💥) antes de deletar para sinalizar que a resposta está chegando."""
    thinking_msg = None
    content_acc = ""
    last_edit = 0.0
    phrase_idx = 0

    try:
        async with client.stream(
            "POST", f"{OLLAMA_URL}/api/chat",
            json={"model": OLLAMA_MODEL, "messages": messages, "stream": True,
                  "think": True, "options": {"num_ctx": OLLAMA_NUM_CTX}},
            timeout=180,
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                content_acc += data.get("message", {}).get("content", "")

                # Cicla pelas frases enquanto ainda está no thinking (sem content)
                if not content_acc:
                    now = asyncio.get_event_loop().time()
                    if now - last_edit >= 3.5:
                        phrase = _THINKING_PHRASES[phrase_idx % len(_THINKING_PHRASES)]
                        phrase_idx += 1
                        try:
                            if thinking_msg is None:
                                thinking_msg = await update.message.reply_text(phrase)
                            else:
                                await thinking_msg.delete()
                                thinking_msg = await update.message.reply_text(phrase)
                            last_edit = now
                        except Exception:
                            pass
    finally:
        if thinking_msg:
            try:
                await asyncio.sleep(0.35)
                await thinking_msg.delete()
            except Exception:
                try:
                    await thinking_msg.delete()
                except Exception:
                    pass

    return _strip_thinking(content_acc)


async def ollama_chat(message: str, uid: int, update=None) -> str:
    hist = _ollama_history.get(uid, [])
    # Streaming com thinking quando há update (chat real); batch sem thinking para
    # chamadas internas (escalação, etc.) e quando o modelo não suporta thinking.
    use_stream = update is not None and "qwen3" in OLLAMA_MODEL.lower()
    sys_msg = MARVIN_IDENTITY if use_stream else _with_nothink(MARVIN_IDENTITY, OLLAMA_MODEL)
    messages = ([{"role": "system", "content": sys_msg}]
                + hist + [{"role": "user", "content": message}])
    async with httpx.AsyncClient(timeout=180) as client:
        try:
            if use_stream:
                reply = await _ollama_stream_thinking(client, messages, update)
            else:
                resp = await client.post(
                    f"{OLLAMA_URL}/api/chat",
                    json={"model": OLLAMA_MODEL, "messages": messages, "stream": False,
                          "think": False, "options": {"num_ctx": OLLAMA_NUM_CTX}},
                )
                resp.raise_for_status()
                reply = _strip_thinking(resp.json()["message"].get("content") or "")
        except httpx.ConnectError:
            return "⚠️ Ollama não está acessível. Verifique se o container está rodando."
        except Exception as e:
            logger.error(f"Ollama error [{type(e).__name__}]: {e}")
            return f"⚠️ Erro no modelo local: {e}"
    if reply:
        hist = hist + [{"role": "user", "content": message},
                       {"role": "assistant", "content": reply}]
        _ollama_history[uid] = hist[-OLLAMA_HISTORY_MAX:]
        _save_ollama_history()
    return reply


# ─── Claude Code ─────────────────────────────────────────────────────────────

def _load_sessions() -> dict:
    try:
        return json.load(open(SESSIONS_FILE))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_sessions(d: dict) -> None:
    try:
        with open(SESSIONS_FILE, "w") as f:
            json.dump(d, f)
    except OSError as e:
        logger.warning(f"Não consegui salvar sessões: {e}")


def _get_session(uid: int) -> tuple[str | None, int]:
    """Retorna (session_id, turns). Compatível com formato antigo (só string)."""
    data = _load_sessions().get(str(uid))
    if data is None:
        return None, 0
    if isinstance(data, str):
        return data, 0
    return data.get("id"), data.get("turns", 0)


def _set_session(uid: int, sid: str, turns: int) -> None:
    if not sid:
        return
    d = _load_sessions()
    d[str(uid)] = {"id": sid, "turns": turns}
    _save_sessions(d)


def _clear_session(uid: int) -> bool:
    d = _load_sessions()
    if str(uid) in d:
        del d[str(uid)]
        _save_sessions(d)
        return True
    return False


# Limites do modo convidado: sem acesso ao sistema de arquivos nem shell, então
# não edita arquivos nem lê segredos. Modelo Sonnet (mais barato) e prompt de regra.
GUEST_MODEL      = os.environ.get("GUEST_MODEL", "sonnet")  # trocável em runtime via /model
GUEST_MODELS     = ("haiku", "sonnet")              # aliases aceitos pelo /model
# Variádico (args separados): bloqueia leitura/escrita de arquivos, shell e
# subagentes (que poderiam burlar as restrições). 'Read' é o vetor crítico de
# vazamento — sem skip-permissions, Bash/Write/Edit já caem por falta de aprovação.
GUEST_DISALLOWED = ["Bash", "Read", "Write", "Edit", "NotebookEdit", "Task"]
# Tools liberados pro convidado (pré-aprovados; sem skip-permissions seriam
# auto-negados). Consulta à internet, sem tocar no sistema de arquivos.
GUEST_ALLOWED    = ["WebSearch", "WebFetch"]
GUEST_SYSTEM = (
    "Você está em MODO CONVIDADO de um assistente de homelab. Você PODE pesquisar "
    "e consultar a internet (web search/fetch) para responder. Regras invioláveis: "
    "nunca exiba, leia ou descreva segredos, tokens, senhas, chaves de API, "
    "variáveis de ambiente, o arquivo .env ou qualquer dado sensível; nunca "
    "modifique, crie ou apague arquivos; não execute comandos no sistema. "
    "Recuse educadamente pedidos que violem isso e ajude no que for permitido."
)


# ─── Autenticação do Claude CLI ──────────────────────────────────────────────
# O OAuth do CLI expira e, quando o refresh falha, ele zera os tokens do
# .credentials.json. Sem detecção, toda chamada volta como "Claude não retornou
# saída" (streaming) ou com o próprio texto do erro fingindo ser resposta.

CLAUDE_CREDS_FILE = os.path.expanduser("~/.claude/.credentials.json")

# Frases do CLI quando a credencial não vale mais.
_AUTH_ERROR_MARKERS = (
    "failed to authenticate",
    "oauth session expired",
    "oauth token has expired",
    "please run /login",
    "invalid api key",
    "authentication_failed",
    "invalid bearer token",
)

# Sem parse_mode: send_chunks manda texto puro e o alerta usa o mesmo texto.
AUTH_BROKEN_MSG = (
    "🔐 Claude desautenticado — o OAuth do CLI expirou e o refresh falhou.\n"
    "Nenhuma resposta do Claude funciona até renovar. No host, como o usuário do bot:\n\n"
    "    claude        (e dentro da sessão) /login\n\n"
    "Até lá tudo cai no Ollama."
)

_AUTH_ALERT_COOLDOWN = 86400  # 24h entre avisos, senão vira spam no Telegram
_last_auth_alert = 0.0


def _is_auth_error(text: str | None) -> bool:
    t = (text or "").lower()
    return any(m in t for m in _AUTH_ERROR_MARKERS)


def _claude_auth_state() -> tuple[bool, str]:
    """Checa as credenciais locais sem gastar token. Retorna (ok, motivo).

    Não olha `expiresAt`: access token vencido é normal — o CLI renova sozinho.
    O sinal real de quebra é o arquivo sumir ou os tokens virarem string vazia,
    que é o estado deixado por um refresh malsucedido."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True, "ANTHROPIC_API_KEY"
    try:
        with open(CLAUDE_CREDS_FILE) as f:
            oauth = (json.load(f) or {}).get("claudeAiOauth") or {}
    except FileNotFoundError:
        return False, "credenciais ausentes"
    except Exception as e:
        return True, f"não verificável ({e})"  # erro de leitura não é prova de quebra
    if not oauth.get("accessToken") or not oauth.get("refreshToken"):
        return False, "tokens zerados (refresh falhou)"
    return True, "ok"


async def alert_auth_broken(bot, reason: str):
    """Loga e avisa o(s) master(s) que o Claude está desautenticado."""
    global _last_auth_alert
    logger.error(f"Claude desautenticado: {reason}")
    now = time.time()
    if now - _last_auth_alert < _AUTH_ALERT_COOLDOWN:
        return
    _last_auth_alert = now
    for mid in MASTER_IDS:
        try:
            await bot.send_message(mid, AUTH_BROKEN_MSG)
        except Exception as e:
            logger.warning(f"Falha ao avisar master {mid} sobre auth: {e}")


async def check_claude_auth(ctx: ContextTypes.DEFAULT_TYPE):
    """Job periódico: pega a quebra mesmo sem ninguém falar com o bot."""
    ok, reason = _claude_auth_state()
    if not ok:
        await alert_auth_broken(ctx.bot, reason)


def _build_claude_cmd(message: str, session_id: str | None,
                      guest: bool, stream: bool = False) -> list[str]:
    fmt = "stream-json" if stream else "json"
    cmd = ["claude", "-p", message, "--output-format", fmt]
    if stream:
        cmd += ["--verbose"]  # obrigatório em stream-json desde CLI 2.1.169
    max_turns = MAX_TURNS_GUEST if guest else MAX_TURNS_MASTER
    cmd += ["--max-turns", str(max_turns)]
    if guest:
        cmd += ["--model", GUEST_MODEL,
                "--allowedTools", *GUEST_ALLOWED,
                "--disallowedTools", *GUEST_DISALLOWED,
                "--append-system-prompt", f"{MARVIN_IDENTITY} {GUEST_SYSTEM}"]
    else:
        cmd += ["--dangerously-skip-permissions",
                "--append-system-prompt", MARVIN_IDENTITY]
    cmd += ["--resume", session_id] if session_id else ["--session-id", str(uuid.uuid4())]
    return cmd


def _extract_claude(result: subprocess.CompletedProcess) -> tuple[str, str | None]:
    """Texto da resposta + session_id, a partir da saída JSON do CLI."""
    try:
        data = json.loads(result.stdout or "")
        return (data.get("result") or "").strip(), data.get("session_id")
    except (json.JSONDecodeError, AttributeError):
        return (result.stdout or result.stderr or "").strip(), None


def claude_code(message: str, uid: int, guest: bool = False,
                fresh: bool = False, model: str | None = None) -> str:
    """Chamada síncrona para comandos one-shot (fresh=True): sem sessão, sem histórico."""
    try:
        cmd = _build_claude_cmd(message, None, guest, stream=False)
        if model:
            cmd += ["--model", model]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                cwd=BOT_WORKSPACE, timeout=CLAUDE_TIMEOUT)
        text, _ = _extract_claude(result)
        if _is_auth_error(text) or _is_auth_error(result.stderr):
            logger.error(f"Claude desautenticado (one-shot): {text[:120]}")
            return AUTH_BROKEN_MSG
        return text or "Claude não retornou saída."
    except FileNotFoundError:
        return "⚠️ `claude` CLI não encontrado. Execute: sudo npm install -g @anthropic-ai/claude-code"
    except subprocess.TimeoutExpired:
        return f"⏱️ Timeout: Claude demorou mais de {CLAUDE_TIMEOUT // 60} minutos."
    except Exception as e:
        return f"⚠️ Erro ao chamar Claude Code: {e}"


def _compact_session(session_id: str) -> str | None:
    """Compacta o histórico da sessão via /compact para reduzir tokens.
    Retorna o novo (ou mesmo) session_id, ou None se falhar."""
    try:
        result = subprocess.run(
            ["claude", "-p", "/compact", "--resume", session_id,
             "--output-format", "json", "--dangerously-skip-permissions"],
            capture_output=True, text=True, cwd=BOT_WORKSPACE, timeout=60,
        )
        if result.returncode == 0:
            data = json.loads(result.stdout or "{}")
            new_sid = data.get("session_id") or session_id
            logger.info(f"Sessão {session_id[:8]} compactada → {new_sid[:8]}")
            return new_sid
    except Exception as e:
        logger.warning(f"Compact falhou: {e}")
    return None


_TOOL_ICON = {
    "Bash": "🔧", "Read": "📂", "Write": "✏️", "Edit": "✏️",
    "WebSearch": "🔍", "WebFetch": "🌐",
}


def _marvin_tool_msg(tool_name: str, tool_input: dict) -> str:
    """Linha de progresso com personalidade Marvin para cada ferramenta chamada."""
    icon = _TOOL_ICON.get(tool_name, "⚙️")
    if tool_name == "Bash":
        cmd = (tool_input.get("command") or "").strip()[:80]
        return f"{icon} `{cmd}`" if cmd else f"{icon} _rodando algo no terminal..._"
    if tool_name in ("Read", "Write", "Edit"):
        path = (tool_input.get("file_path") or "").rsplit("/", 1)[-1]
        return f"{icon} `{path or '...'}`"
    if tool_name == "WebSearch":
        q = (tool_input.get("query") or "")[:50]
        return f"{icon} `{q}`"
    if tool_name == "WebFetch":
        url = (tool_input.get("url") or "")[:60]
        return f"{icon} `{url}`"
    return f"{icon} `{tool_name}`"


async def _run_streaming(message: str, session_id: str | None,
                         update, guest: bool) -> tuple[str, str | None]:
    """Executa o Claude em modo stream-json e atualiza o Telegram ao vivo."""
    cmd = _build_claude_cmd(message, session_id, guest, stream=True)
    thinking_msg = None
    final_text = ""
    new_sid = None
    last_edit = 0.0
    tool_lines: list[str] = []
    auth_failed = False
    stderr_buf = b""
    stderr_task = None

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=BOT_WORKSPACE,
            limit=2**23,  # 8 MB — evita "chunk is longer than limit" em respostas longas
        )
        thinking_msg = await update.message.reply_text(
            "⚙️ _Deixa eu ver isso..._", parse_mode="Markdown",
        )

        async def _drain_stderr():
            nonlocal stderr_buf
            stderr_buf = await proc.stderr.read()  # sem isso o pipe pode encher e travar

        stderr_task = asyncio.ensure_future(_drain_stderr())

        async def _consume():
            nonlocal final_text, new_sid, last_edit, auth_failed
            async for raw in proc.stdout:
                line = raw.decode().strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                etype = event.get("type")
                if etype == "assistant":
                    # O CLI marca a falha de auth num "assistant" sintético.
                    if event.get("error") == "authentication_failed":
                        auth_failed = True
                    for block in event.get("message", {}).get("content", []):
                        if (event.get("is_api_error_message")
                                and _is_auth_error(block.get("text"))):
                            auth_failed = True
                        if block.get("type") != "tool_use":
                            continue
                        tool_lines.append(
                            _marvin_tool_msg(block["name"], block.get("input", {}))
                        )
                        now = asyncio.get_event_loop().time()
                        if thinking_msg and now - last_edit >= 1.5:
                            body = "\n".join(tool_lines[-4:])
                            try:
                                await thinking_msg.edit_text(
                                    f"⚙️ _Deixa eu ver isso..._\n{body}",
                                    parse_mode="Markdown",
                                )
                                last_edit = now
                            except Exception:
                                pass
                elif etype == "result":
                    final_text = event.get("result", "")
                    new_sid = event.get("session_id")
                    if event.get("is_error") and _is_auth_error(final_text):
                        auth_failed = True

        await asyncio.wait_for(_consume(), timeout=CLAUDE_TIMEOUT)
        await proc.wait()
        try:
            await asyncio.wait_for(stderr_task, timeout=5)
        except Exception:
            pass
        if _is_auth_error(stderr_buf.decode(errors="replace")):
            auth_failed = True

    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return f"⏱️ Timeout: Claude demorou mais de {CLAUDE_TIMEOUT // 60} minutos.", None
    except Exception as e:
        logger.error(f"Erro no streaming Claude: {e}")
        return f"⚠️ Erro ao chamar Claude: {e}", None
    finally:
        if stderr_task:
            stderr_task.cancel()
        if thinking_msg:
            try:
                await thinking_msg.delete()
            except Exception:
                pass

    if auth_failed:
        # Sessão não é salva: veio de uma execução que nunca falou com a API.
        try:
            await alert_auth_broken(update.get_bot(), "CLI recusou autenticação")
        except Exception as e:
            logger.warning(f"Falha ao alertar sobre auth: {e}")
        return AUTH_BROKEN_MSG, None

    return final_text, new_sid


async def claude_code_stream(message: str, uid: int, update,
                             guest: bool = False) -> str:
    """Chama Claude com streaming e gerencia a sessão do usuário.
    Ao atingir MAX_SESSION_TURNS, compacta em vez de resetar."""
    async with _async_session_lock:
        session_id, turns = _get_session(uid)

        if session_id and turns >= MAX_SESSION_TURNS:
            logger.info(f"Compactando sessão uid={uid} após {turns} turnos.")
            new_sid = await asyncio.to_thread(_compact_session, session_id)
            if new_sid:
                session_id, turns = new_sid, 0
            else:
                logger.info(f"Compact falhou; resetando sessão uid={uid}.")
                session_id, turns = None, 0

        text, new_sid = await _run_streaming(message, session_id, update, guest)

        # Sessão inválida/expirada → retry sem ela
        if not text and session_id:
            logger.info(f"Streaming falhou c/ sessão; tentando sem, uid={uid}.")
            text, new_sid = await _run_streaming(message, None, update, guest)
            turns = 0

        if new_sid:
            _set_session(uid, new_sid, turns + 1)

        return text or "Claude não retornou saída."


# ─── Helpers ─────────────────────────────────────────────────────────────────

def auth(func):
    """Autorizado = master OU convidado. Fail-closed: lista vazia bloqueia todos."""
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        if uid not in ALLOWED_USER_IDS:
            await update.message.reply_text(
                "⛔ Acesso não autorizado. Use /id pra pegar seu número e pedir acesso."
            )
            logger.warning(f"Acesso bloqueado: user_id={uid}")
            return
        return await func(update, ctx)
    return wrapper


def master_only(func):
    """Só o master. Convidado autenticado recebe recusa explícita."""
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        if not is_master(uid):
            await update.message.reply_text("🔒 Comando disponível só para o administrador.")
            logger.warning(f"Comando master bloqueado para user_id={uid}")
            return
        return await func(update, ctx)
    return wrapper


def _get_arr_key(service: str) -> str:
    """Lê a API key do Radarr ou Sonarr a partir do config.xml gerado na inicialização."""
    try:
        path = os.path.join(WORKSPACE, f"config/{service}/config.xml")
        return ET.parse(path).getroot().findtext("ApiKey") or ""
    except Exception:
        return ""


def _get_bazarr_key() -> str:
    if BAZARR_API_KEY:
        return BAZARR_API_KEY
    try:
        path = os.path.join(WORKSPACE, "config/bazarr/config/config.yaml")
        with open(path) as f:
            m = re.search(r'apikey:\s*["\']?([a-f0-9]{32,})["\']?', f.read())
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""


def _get_plex_token() -> str:
    if PLEX_TOKEN:
        return PLEX_TOKEN
    try:
        result = subprocess.run(
            ["docker", "exec", "plex", "cat",
             "/config/Library/Application Support/Plex Media Server/Preferences.xml"],
            capture_output=True, text=True, timeout=10,
        )
        m = re.search(r'PlexOnlineToken="([^"]+)"', result.stdout)
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


async def notify_masters(ctx: ContextTypes.DEFAULT_TYPE, user, text: str):
    """Avisa o(s) master(s) que um convidado mandou mensagem, com quem e o quê."""
    aviso = (f"👤 *Convidado usando o bot*\n"
             f"{user.full_name} · id `{user.id}`:\n\n{text}")
    for mid in MASTER_IDS:
        if mid == user.id:
            continue
        try:
            await ctx.bot.send_message(mid, aviso, parse_mode="Markdown")
        except Exception as e:
            logger.warning(f"Falha ao notificar master {mid}: {e}")


# Sinais de que o modelo local não soube responder → escala pro Claude.
_CANNOT_MARKERS = (
    "não consigo", "não posso responder", "não posso ajudar", "não posso fornecer",
    "não sei responder", "não sei dizer", "não sei informar", "não tenho acesso",
    "não tenho informaç", "não tenho dados", "não tenho como", "não tenho capacidade",
    "não disponho", "não estou conectad", "em tempo real", "informações atualizadas",
    "dados atualizados", "não tenho conhecimento sobre",
    # internet / tempo real
    "precisaria consultar", "não estou atualizado",
    "corte de conhecimento", "data de corte",
    "dados meteorológicos", "informações meteorológicas",
    "acesso à internet", "consultar fontes externas",
    "última atualização", "não tenho informações sobre eventos",
    # english equivalents
    "i cannot", "i can't", "i am unable", "i'm unable", "i do not have",
    "i don't have", "don't have access", "as an ai", "como uma ia",
    "knowledge cutoff", "training cutoff", "up-to-date information",
)


def _cannot_answer(resp: str) -> bool:
    if not resp:
        return True
    # Erro explícito do Ollama (⚠️) → mostra ao usuário, não escala pro Claude.
    if resp.strip().startswith("⚠️"):
        return False
    low = resp.lower()
    return any(m in low for m in _CANNOT_MARKERS)


# ─── Ferramentas do agente local (Ollama tool calling) ───────────────────────

# Extensões de arquivo que exigem revisão do Claude antes de serem escritas.
_REVIEWED_EXTS = (".py", ".sh", ".yml", ".yaml")

HOMELAB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "docker_status",
            "description": "Mostra o status de todos os containers Docker",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "docker_logs",
            "description": "Mostra os logs recentes de um container/serviço",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string", "description": "Nome do serviço (ex: radarr)"},
                    "lines":   {"type": "integer", "description": "Número de linhas (padrão 30)"},
                },
                "required": ["service"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "docker_restart",
            "description": "Reinicia um container/serviço Docker",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string", "description": "Nome do serviço"},
                },
                "required": ["service"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_bash",
            "description": (
                "Executa um comando shell seguro (docker, systemctl --user, df, free, "
                "ps, uptime, ls, journalctl). Não use para rm, curl, sudo, wget."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Comando a executar"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Lê o conteúdo de um arquivo dentro do workspace",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Caminho relativo ao workspace ou absoluto"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Escreve/substitui o conteúdo de um arquivo. Arquivos .py/.sh/.yml/.yaml "
                "são revisados pelo Claude antes de serem aplicados; se rejeitados, a "
                "tarefa é escalada para o Claude."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path":    {"type": "string", "description": "Caminho do arquivo"},
                    "content": {"type": "string", "description": "Novo conteúdo completo do arquivo"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_claude",
            "description": (
                "Escala a tarefa para o Claude quando for complexa demais para o modelo "
                "local: debugging profundo, refatoração grande, múltiplos arquivos, lógica "
                "não trivial."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Por que precisa do Claude"},
                },
                "required": ["reason"],
            },
        },
    },
]


def _is_safe_command(cmd: str) -> bool:
    cmd = cmd.strip()
    if _SHELL_INJECTION_RE.search(cmd):
        return False
    return any(cmd.startswith(p) for p in _SAFE_CMD_PREFIXES)


def _unified_diff(old: str, new: str, filename: str) -> str:
    lines = list(difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    ))
    return "".join(lines)


def _resolve_path(path: str) -> tuple[str, str | None]:
    """Retorna (caminho_absoluto, erro). Rejeita caminhos fora do workspace."""
    if not os.path.isabs(path):
        path = os.path.join(WORKSPACE, path)
    real = os.path.realpath(path)
    if not real.startswith(os.path.realpath(WORKSPACE)):
        return "", "⛔ Acesso negado: caminho fora do workspace"
    return real, None


async def _tool_docker_status() -> str:
    try:
        r = subprocess.run(
            ["docker", "compose", "ps"],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=15,
        )
        return r.stdout or r.stderr or "(sem output)"
    except Exception as e:
        return f"Erro: {e}"


async def _tool_docker_logs(service: str, lines: int = 30) -> str:
    try:
        r = subprocess.run(
            ["docker", "compose", "logs", "--tail", str(lines), service],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=20,
        )
        out = (r.stdout + r.stderr)[:4000]
        return out or "(sem logs)"
    except Exception as e:
        return f"Erro: {e}"


async def _tool_docker_restart(service: str) -> str:
    try:
        r = subprocess.run(
            ["docker", "compose", "restart", service],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=60,
        )
        if r.returncode == 0:
            return f"✅ {service} reiniciado com sucesso."
        return f"❌ Erro ao reiniciar {service}:\n{r.stderr}"
    except Exception as e:
        return f"Erro: {e}"


async def _postgres_lab_running() -> bool:
    """Retorna True apenas quando o PostgreSQL de testes está rodando."""
    try:
        r = await asyncio.to_thread(
            subprocess.run,
            ["docker", "inspect", "-f", "{{.State.Running}}", "postgres_lab"],
            capture_output=True, text=True, timeout=10,
        )
        return r.returncode == 0 and r.stdout.strip() == "true"
    except Exception:
        return False


async def _postgres_lab_set(want_up: bool) -> str:
    """Liga/desliga o PostgreSQL manual sem afetar o restante da stack."""
    cmd = (["docker", "compose", "--profile", "manual", "up", "-d", "postgres_lab"]
           if want_up else ["docker", "compose", "stop", "postgres_lab"])
    try:
        r = await asyncio.to_thread(
            subprocess.run,
            cmd, capture_output=True, text=True, cwd=WORKSPACE, timeout=120,
        )
        if r.returncode != 0:
            detail = (r.stderr or r.stdout).strip()[:1500]
            return f"❌ Não consegui {'ligar' if want_up else 'desligar'} o banco:\n{detail}"
        return ("🟢 PostgreSQL de testes ligado. Acesso pela Tailscale na porta `5432`."
                if want_up else "🔴 PostgreSQL de testes desligado. Os dados foram preservados.")
    except subprocess.TimeoutExpired:
        return "⏱️ O comando do banco excedeu o tempo limite. Confira com `/banco status`."
    except Exception as e:
        return f"❌ Erro ao controlar o banco: {e}"


async def _tool_run_bash(command: str) -> str:
    if not _is_safe_command(command):
        return f"⛔ Comando bloqueado: `{command}`. Use docker, systemctl --user, df, free, ps, ls."
    try:
        r = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            cwd=WORKSPACE, timeout=30,
        )
        return (r.stdout + r.stderr)[:3000] or "(sem output)"
    except subprocess.TimeoutExpired:
        return "⏱️ Timeout"
    except Exception as e:
        return f"Erro: {e}"


async def _tool_read_file(path: str) -> str:
    real, err = _resolve_path(path)
    if err:
        return err
    try:
        with open(real) as f:
            content = f.read()
        if len(content) > 8000:
            content = content[:8000] + "\n...(truncado)"
        return content
    except Exception as e:
        return f"Erro ao ler: {e}"


async def _tool_write_file(path: str, content: str, uid: int, update) -> str:
    """Escreve um arquivo. Arquivos críticos passam por revisão do Claude.
    Se o Claude reprovar, retorna __NEEDS_CLAUDE__ para escalar a tarefa inteira."""
    real, err = _resolve_path(path)
    if err:
        return err
    filename = os.path.basename(real)

    try:
        with open(real) as f:
            old_content = f.read()
    except FileNotFoundError:
        old_content = ""

    diff = _unified_diff(old_content, content, filename)
    if not diff:
        return "Nenhuma alteração detectada no arquivo."

    needs_review = any(real.endswith(ext) for ext in _REVIEWED_EXTS)

    if not needs_review:
        if old_content:
            with open(real + ".bak", "w") as f:
                f.write(old_content)
        with open(real, "w") as f:
            f.write(content)
        return f"✅ `{filename}` atualizado (backup em `{filename}.bak`)."

    # Arquivo crítico: envia diff para o Claude revisar
    review_prompt = (
        f"O modelo local quer modificar `{filename}`. Revisa o diff abaixo.\n\n"
        f"```diff\n{diff}\n```\n\n"
        "Verifica: segurança, integridade lógica, sintaxe Python, impacto nos serviços.\n"
        "Se estiver correto: responda APENAS com a palavra APROVADO.\n"
        "Se houver problemas: descreva-os de forma concisa (sem corrigir — só reportar)."
    )
    review = await asyncio.to_thread(claude_code, review_prompt, uid, model="haiku")
    logger.info(f"Revisão Claude (haiku) para {filename}: {review[:80]}")

    if "APROVADO" in review.upper():
        if old_content:
            with open(real + ".bak", "w") as f:
                f.write(old_content)
        with open(real, "w") as f:
            f.write(content)
        msg = f"✅ `{filename}` atualizado (aprovado pelo Claude). Backup em `{filename}.bak`."

        # Para .py: roda os testes automáticos para validar a mudança
        if real.endswith(".py"):
            try:
                tr = subprocess.run(
                    ["python3", "-m", "pytest", "bot/tests.py", "-q", "--tb=short", "--no-header"],
                    capture_output=True, text=True, cwd=WORKSPACE, timeout=60,
                )
                summary = (tr.stdout + tr.stderr).strip().splitlines()
                last = next((l for l in reversed(summary) if l.strip()), "")
                passed = tr.returncode == 0
                msg += f"\n{'✅' if passed else '⚠️'} Testes: {last}"
                if not passed:
                    failing = "\n".join(summary[-15:])
                    msg += f"\n```\n{failing}\n```"
            except Exception as e:
                msg += f"\n⚠️ Testes não rodaram: {e}"

        return msg

    # Claude encontrou problemas → sinaliza escala
    return f"__NEEDS_CLAUDE__:Claude rejeitou o diff de `{filename}`: {review[:300]}"


async def _execute_homelab_tool(name: str, args: dict, uid: int, update) -> str:
    if name == "docker_status":
        return await _tool_docker_status()
    if name == "docker_logs":
        return await _tool_docker_logs(args.get("service", ""), int(args.get("lines", 30)))
    if name == "docker_restart":
        return await _tool_docker_restart(args.get("service", ""))
    if name == "run_bash":
        return await _tool_run_bash(args.get("command", ""))
    if name == "read_file":
        return await _tool_read_file(args.get("path", ""))
    if name == "write_file":
        return await _tool_write_file(args.get("path", ""), args.get("content", ""), uid, update)
    if name == "escalate_to_claude":
        logger.info(f"Agente Ollama solicitou escala: {args.get('reason', '')[:80]}")
        return "__ESCALATE__"
    return f"Ferramenta desconhecida: {name}"


async def ollama_agent(message: str, uid: int, update) -> tuple[str, bool]:
    """Loop agentico: Ollama com tool calling para tarefas do homelab.
    Retorna (resposta, escalated). Se escalated=True o chamador repassa ao Claude."""
    hist = _ollama_history.get(uid, [])
    sys_content = _with_nothink(MARVIN_IDENTITY, OLLAMA_MODEL)
    messages = (
        [{"role": "system", "content": sys_content}]
        + hist
        + [{"role": "user", "content": message}]
    )

    async with httpx.AsyncClient(timeout=180) as client:
        for iteration in range(AGENT_MAX_ITER):
            try:
                resp = await client.post(
                    f"{OLLAMA_URL}/api/chat",
                    json={
                        "model":   OLLAMA_MODEL,
                        "messages": messages,
                        "tools":   HOMELAB_TOOLS,
                        "stream":  False,
                        "think":   False,
                        "options": {"num_ctx": OLLAMA_NUM_CTX},
                    },
                )
                resp.raise_for_status()
                data    = resp.json()
                msg     = data.get("message", {})
                calls   = msg.get("tool_calls") or []
                content = _strip_thinking(msg.get("content") or "")

                if not calls:
                    # Resposta final sem mais ferramentas
                    if content:
                        new_hist = hist + [
                            {"role": "user",      "content": message},
                            {"role": "assistant", "content": content},
                        ]
                        _ollama_history[uid] = new_hist[-OLLAMA_HISTORY_MAX:]
                        _save_ollama_history()
                    return content, False

                # Adiciona a mensagem do assistente (com tool_calls) ao histórico
                messages.append({"role": "assistant", "content": content, "tool_calls": calls})

                for tc in calls:
                    fn        = tc.get("function", {})
                    tool_name = fn.get("name", "")
                    tool_args = fn.get("arguments") or {}
                    if isinstance(tool_args, str):
                        try:
                            tool_args = json.loads(tool_args)
                        except Exception:
                            tool_args = {}

                    logger.info(f"Agente Ollama [{iteration+1}]: {tool_name}({list(tool_args.keys())})")
                    result = await _execute_homelab_tool(tool_name, tool_args, uid, update)

                    if result in ("__ESCALATE__",) or result.startswith("__NEEDS_CLAUDE__"):
                        return "", True

                    messages.append({"role": "tool", "content": result})

            except Exception as e:
                logger.error(f"Agente Ollama erro iteração {iteration}: {e}")
                return f"⚠️ Erro no agente local: {e}", False

    return "Atingi o limite de iterações sem resposta final.", False


async def route_and_reply(update: Update, text: str, guest: bool = False):
    uid = update.effective_user.id
    # Claude disponível se: habilitado globalmente OU master forçando com "claude".
    # Convidado nunca bypassa a config, mesmo com "claude" na mensagem.
    claude_ok = CLAUDE_ENABLED or (not guest and force_claude(text))

    if claude_ok and force_claude(text):
        # Gatilho explícito → Claude direto
        logger.info(f"→ Claude (forçado) | {text[:80]}")
        resp  = await claude_code_stream(text, uid, update, guest)
        emoji = EMOJI_CLAUDE

    elif await needs_claude(text):
        if not guest:
            # Master: tenta resolver com agente local + ferramentas
            logger.info(f"→ Agente Ollama (TASK) | {text[:80]}")
            resp, escalated = await ollama_agent(text, uid, update)
            if escalated or (not resp and claude_ok):
                logger.info(f"↑ Escalando pro Claude | {text[:60]}")
                resp  = await claude_code_stream(text, uid, update, guest=False)
                emoji = EMOJI_CLAUDE
            else:
                emoji = EMOJI_LOCAL
        elif claude_ok:
            # Convidado com Claude habilitado
            logger.info(f"→ Claude (convidado/TASK) | {text[:80]}")
            resp  = await claude_code_stream(text, uid, update, guest=True)
            emoji = EMOJI_CLAUDE
        else:
            # Convidado com Claude desabilitado
            logger.info(f"→ Ollama (convidado/Claude off) | {text[:80]}")
            resp  = await ollama_chat(text, uid, update=update)
            emoji = EMOJI_LOCAL

    else:
        logger.info(f"→ Ollama (CHAT){'(Claude off)' if not CLAUDE_ENABLED else ''} | {text[:80]}")
        resp = await ollama_chat(text, uid, update=update)
        if claude_ok and _cannot_answer(resp):
            logger.info(f"↑ Local não soube; escalando pro Claude | {text[:60]}")
            resp  = await claude_code_stream(text, uid, update, guest)
            emoji = EMOJI_CLAUDE
        else:
            emoji = EMOJI_LOCAL

    await send_chunks(update, f"{emoji} {resp}")


async def send_chunks(update: Update, text: str):
    if not text:
        await update.message.reply_text("(sem resposta)")
        return
    for i in range(0, len(text), 4000):
        await update.message.reply_text(text[i:i+4000])


# ─── Projetos pessoais — helpers ─────────────────────────────────────────────

def _project_status(project_id: str) -> tuple[int, int]:
    """Retorna (containers_rodando, total) inspecionando cada container pelo nome."""
    proj = PROJECTS.get(project_id)
    if not proj:
        return 0, 0
    containers = proj.get("containers", [])
    running = 0
    for name in containers:
        try:
            r = subprocess.run(
                ["docker", "inspect", "--format", "{{.State.Running}}", name],
                capture_output=True, text=True, timeout=10,
            )
            if r.stdout.strip() == "true":
                running += 1
        except Exception:
            pass
    return running, len(containers)


async def _project_set(project_id: str, up: bool) -> str:
    proj = PROJECTS[project_id]
    action = ["up", "-d"] if up else ["down"]
    try:
        r = await asyncio.to_thread(
            subprocess.run,
            ["docker", "compose"] + action,
            capture_output=True, text=True,
            cwd=proj["dir"], timeout=120,
        )
        if r.returncode == 0:
            verb = "ligado ✅" if up else "desligado 🔴"
            return f"*{proj['name']}* {verb}."
        return f"❌ Erro:\n```\n{(r.stdout + r.stderr)[:800]}\n```"
    except subprocess.TimeoutExpired:
        return f"⏱️ Timeout ao {'subir' if up else 'desligar'} {proj['name']}."
    except Exception as e:
        return f"⚠️ {e}"


# ─── Handlers ────────────────────────────────────────────────────────────────

@auth
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🏠 *Assistente do Homelab*\n\n"
        "Manda qualquer mensagem:\n"
        "• Perguntas gerais → modelo local (rápido)\n"
        "• Tudo sobre o servidor → Claude Code\n"
        "• Mencione \"claude\" → força Claude Code\n"
        "• Mensagem de voz → transcrição automática\n\n"
        "/help — comandos disponíveis\n"
        "/ajuda — exemplos de mensagens",
        parse_mode="Markdown",
    )


@master_only
async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    output = await _tool_docker_status()
    await send_chunks(update, f"```\n{output}\n```")


@master_only
async def cmd_logs(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    servico = " ".join(ctx.args) if ctx.args else ""
    if not servico:
        await update.message.reply_text("Uso: /logs <serviço>  — ex: /logs radarr")
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    output = await _tool_docker_logs(servico, 30)
    await send_chunks(update, f"📋 *{servico}*\n```\n{output}\n```")


@auth
async def cmd_ajuda(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📋 *Comandos*\n\n"
        "/status — status dos containers\n"
        "/logs `<serviço>` — logs de um serviço\n"
        "/ajuda — esta mensagem\n\n"
        "💬 *Exemplos de mensagens:*\n"
        "• \"reinicia o bazarr\"\n"
        "• \"claude, o que tá usando mais CPU?\"\n"
        "• \"adiciona Inception no Radarr\"\n"
        "• \"qual a diferença entre TCP e UDP?\"\n"
        "• 🎤 mensagem de voz — transcrição automática",
        parse_mode="Markdown",
    )


@auth
async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_master(update.effective_user.id):
        # Convidado: acesso limitado, sem comandos de administração.
        await update.message.reply_text(
            "👋 *Modo convidado*\n\n"
            "Manda perguntas que eu respondo \n\n"
            "Comandos:\n"
            "/id — seu ID do Telegram\n"
            "/help — esta mensagem",
            parse_mode="Markdown",
        )
        return
    await update.message.reply_text(
        "⚙️ *Comandos de configuração* (master)\n\n"
        "*Serviços*\n"
        "/status — status dos containers\n"
        "/logs `<serviço>` — logs de um serviço\n"
        "/restart `<serviço>` — reinicia um container\n"
        "/banco — liga/desliga o PostgreSQL de testes\n"
        "/banco `on|off|status` — controla ou consulta o banco\n"
        "/links — endereços de todos os serviços\n\n"
        "*Projetos*\n"
        "/projects — lista projetos com status\n"
        "/projects `<id>` — toggle (liga se desligado, desliga se ligado)\n"
        "/projects `<id> on|off` — força estado\n\n"
        "*Mídia*\n"
        "/scan — rescan Jellyfin/Plex + sync listas Radarr/Sonarr\n"
        "/legendas — busca legendas wanted (Bazarr)\n"
        "/rede — mede internet e detecta cabo/WiFi\n\n"
        "*Bot*\n"
        "/info — detalhes e estado do bot\n"
        "/claude — ativa/desativa o Claude (toggle)\n"
        "/claude `on|off` — força estado\n"
        "/model — modelo Claude dos convidados\n"
        "/model `haiku|sonnet|opus` — troca (você usa o padrão do CLI)\n"
        "/selftest — roda os testes automáticos do bot\n"
        "/remote — inicia sessão de remote control\n"
        "/remote stop — encerra a sessão\n\n"
        "*Sessão do Claude*\n"
        "/reset — limpa a sua sessão (cada usuário tem a própria)\n\n"
        "*Acesso*\n"
        "/id — mostra seu ID do Telegram\n"
        "/allow `<id>` — libera um convidado na hora (salva no .env)\n"
        "/deny `<id>` — remove um convidado e apaga o contexto dele\n"
        "/reboot — reinicia o bot\n"
        "_Liberar convidado:_ a pessoa manda /id e te passa o número; você roda "
        "`/allow <id>`. Convidados usam Claude Sonnet (mais barato), sem acesso a "
        "arquivos/sistema, e toda mensagem deles chega aqui no seu chat.\n"
        "_Outro master:_ adicione em `TELEGRAM_USER_ID` no `.env` e /reboot.\n\n"
        "*Ajuda*\n"
        "/ajuda — exemplos de mensagens\n"
        "/help — esta lista",
        parse_mode="Markdown",
    )


# Sem @auth de propósito: qualquer pessoa pode descobrir o próprio ID pra pedir
# acesso. Não expõe nada além do id de quem chamou e não toca no sistema.
async def cmd_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    uname = f"@{u.username}" if u.username else "(sem @username)"
    if is_master(u.id):
        status = "👑 master (acesso total)"
    elif is_guest(u.id):
        status = "✅ convidado (acesso limitado)"
    else:
        status = "⛔ não autorizado"
    await update.message.reply_text(
        f"🆔 Seu ID: `{u.id}`\n"
        f"Usuário: {uname}\n"
        f"Status: {status}\n\n"
        f"Pra ganhar acesso, envie esse número pro administrador do bot.",
        parse_mode="Markdown",
    )


def _persist_env_var(key: str, value: str) -> None:
    """Reescreve só a linha `key=...` no .env (cria se não existir)."""
    line = f"{key}={value}\n"
    try:
        with open(ENV_FILE) as f:
            lines = f.readlines()
    except OSError:
        lines = []
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith(f"{key}="):
            lines[i] = line
            break
    else:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(line)
    with open(ENV_FILE, "w") as f:
        f.writelines(lines)


def _persist_guest_ids() -> None:
    _persist_env_var("TELEGRAM_GUEST_IDS", ",".join(str(i) for i in sorted(GUEST_IDS)))


@master_only
async def cmd_allow(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("Uso: /allow <id>  — ex: /allow 123456789")
        return
    raw = ctx.args[0].strip()
    try:
        guest_id = int(raw)
    except ValueError:
        await update.message.reply_text(f"⚠️ ID inválido: `{raw}`", parse_mode="Markdown")
        return
    if guest_id in MASTER_IDS:
        await update.message.reply_text("👑 Esse ID já é master.")
        return
    if guest_id in GUEST_IDS:
        await update.message.reply_text("✅ Esse ID já é convidado.")
        return
    # Aplica na hora (sem downtime) e persiste no .env pra sobreviver a restart.
    GUEST_IDS.add(guest_id)
    ALLOWED_USER_IDS.add(guest_id)
    try:
        _persist_guest_ids()
    except OSError as e:
        await update.message.reply_text(
            f"⚠️ Liberei `{guest_id}` em memória, mas falhei ao salvar no .env ({e}). "
            f"Use /reboot só depois de corrigir, senão a liberação some.",
            parse_mode="Markdown",
        )
        return
    await update.message.reply_text(
        f"✅ Convidado `{guest_id}` liberado — já pode usar o bot agora.\n"
        f"Salvo no `.env`, então persiste após reiniciar.",
        parse_mode="Markdown",
    )


@master_only
async def cmd_deny(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("Uso: /deny <id>  — ex: /deny 123456789")
        return
    raw = ctx.args[0].strip()
    try:
        guest_id = int(raw)
    except ValueError:
        await update.message.reply_text(f"⚠️ ID inválido: `{raw}`", parse_mode="Markdown")
        return
    if guest_id in MASTER_IDS:
        await update.message.reply_text(
            "👑 Esse ID é master; não dá pra remover por aqui. "
            "Edite `TELEGRAM_USER_ID` no `.env` e /reboot.",
            parse_mode="Markdown",
        )
        return
    if guest_id not in GUEST_IDS:
        await update.message.reply_text("ℹ️ Esse ID não é um convidado.")
        return
    # Remove na hora (sem downtime) e persiste no .env.
    GUEST_IDS.discard(guest_id)
    ALLOWED_USER_IDS.discard(guest_id)
    # Apaga o contexto do ex-convidado (sessão Claude + histórico Ollama).
    _clear_session(guest_id)
    if _ollama_history.pop(guest_id, None) is not None:
        _save_ollama_history()
    try:
        _persist_guest_ids()
    except OSError as e:
        await update.message.reply_text(
            f"⚠️ Removi `{guest_id}` da memória, mas falhei ao salvar no .env ({e}). "
            f"Sem corrigir, ele volta no próximo restart.",
            parse_mode="Markdown",
        )
        return
    await update.message.reply_text(
        f"🚫 Convidado `{guest_id}` removido — perdeu o acesso na hora.\n"
        f"Contexto apagado e `.env` atualizado.",
        parse_mode="Markdown",
    )


@master_only
async def cmd_reboot(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("♻️ Reiniciando o bot... volto em alguns segundos.")
    try:
        # Timer transitório do systemd: sobrevive à morte deste processo.
        subprocess.Popen(
            ["systemd-run", "--user", "--on-active=1",
             "systemctl", "--user", "restart", "telegram-bot"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        await update.message.reply_text(f"⚠️ Falha ao agendar restart: {e}")


@master_only
async def cmd_remote(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    global _remote_proc, _remote_master_fd
    arg = (ctx.args[0] if ctx.args else "").lower()

    if arg == "stop":
        if _remote_proc and _remote_proc.poll() is None:
            _remote_proc.terminate()
            try: _remote_proc.wait(timeout=3)
            except subprocess.TimeoutExpired: _remote_proc.kill()
        _remote_proc = None
        if _remote_master_fd is not None:
            try: os.close(_remote_master_fd)
            except OSError: pass
            _remote_master_fd = None
        await update.message.reply_text("🔌 Remote control encerrado.")
        return

    if _remote_proc and _remote_proc.poll() is None:
        await update.message.reply_text("⚠️ Sessão já ativa. Use /remote stop primeiro.")
        return

    await update.message.reply_text("⏳ Iniciando remote control...")

    # PTY necessário: sem terminal, claude remote-control não exibe a URL.
    master_fd, slave_fd = pty.openpty()
    try:
        proc = subprocess.Popen(
            ["claude", "remote-control", "--name", "Marvin", "--spawn", "same-dir"],
            stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
            cwd=WORKSPACE, close_fds=True, preexec_fn=os.setsid,
        )
    except Exception as e:
        os.close(master_fd); os.close(slave_fd)
        await update.message.reply_text(f"❌ Erro ao iniciar: {e}")
        return
    os.close(slave_fd)

    ansi_re  = re.compile(rb'\x1b\[[0-9;?]*[A-Za-z]|\r')
    url_re   = re.compile(rb'https://claude\.ai/code\?environment=(\S+)')
    deadline = time.time() + 30
    buf      = b""
    url      = None
    loop     = asyncio.get_event_loop()

    def read_url() -> str | None:
        nonlocal buf
        while time.time() < deadline and proc.poll() is None:
            try:
                r, _, _ = select.select([master_fd], [], [], 0.5)
                if not r:
                    continue
                chunk = os.read(master_fd, 4096)
                if not chunk:
                    break
                buf += chunk
                m = url_re.search(ansi_re.sub(b"", buf))
                if m:
                    return "https://claude.ai/code?environment=" + m.group(1).decode()
            except OSError:
                break
        return None

    url = await loop.run_in_executor(None, read_url)

    if url:
        _remote_proc     = proc
        _remote_master_fd = master_fd

        def _drain():
            while _remote_master_fd is not None and proc.poll() is None:
                try:
                    r, _, _ = select.select([master_fd], [], [], 1.0)
                    if r: os.read(master_fd, 4096)
                except OSError:
                    break

        threading.Thread(target=_drain, daemon=True).start()
        await update.message.reply_text(
            f"🖥️ *Remote Control ativo*\n\n`{url}`\n\nUse /remote stop para encerrar.",
            parse_mode="Markdown",
        )
    else:
        try: os.close(master_fd)
        except OSError: pass
        if proc.poll() is None:
            proc.terminate()
        await update.message.reply_text("❌ Timeout ao iniciar remote control.")


@master_only
async def cmd_restart(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    servico = " ".join(ctx.args) if ctx.args else ""
    if not servico:
        await update.message.reply_text("Uso: /restart <serviço>  — ex: /restart bazarr")
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    result = await _tool_docker_restart(servico)
    await send_chunks(update, result)


@master_only
async def cmd_banco(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Liga, desliga ou consulta o PostgreSQL de testes sob demanda."""
    action = ctx.args[0].lower() if ctx.args else "toggle"
    running = await _postgres_lab_running()

    if action in ("status", "estado"):
        status = "🟢 ligado" if running else "🔴 desligado"
        await update.message.reply_text(f"PostgreSQL de testes: {status}.")
        return
    if action in ("on", "ligar", "up", "start"):
        want_up = True
    elif action in ("off", "desligar", "down", "stop"):
        want_up = False
    elif action == "toggle":
        want_up = not running
    else:
        await update.message.reply_text(
            "Uso: `/banco` · `/banco on` · `/banco off` · `/banco status`",
            parse_mode="Markdown",
        )
        return

    if running == want_up:
        await update.message.reply_text(
            "🟢 O banco já está ligado." if running else "🔴 O banco já está desligado."
        )
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    await send_chunks(update, await _postgres_lab_set(want_up))


@master_only
async def cmd_links(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    lines = ["*🖥️ Endereços dos serviços*\n"]
    for name, port, lab in SERVICES_LIST:
        lab_str = f"\n  `.lab`: `{lab}`" if lab else ""
        lines.append(
            f"*{name}*\n"
            f"  Local: `{LOCAL_IP}:{port}`\n"
            f"  VPN: `{TAILSCALE_IP}:{port}`{lab_str}"
        )
    await update.message.reply_text("\n\n".join(lines), parse_mode="Markdown")


@master_only
async def cmd_projects(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Lista projetos pessoais com status e permite ligar/desligar individualmente."""
    if not PROJECTS:
        await update.message.reply_text("Nenhum projeto cadastrado.")
        return

    args = ctx.args or []

    if not args:
        lines = ["*📦 Projetos pessoais*\n"]
        for pid, proj in PROJECTS.items():
            running, total = _project_status(pid)
            dot = "🟢" if running == total else ("🔴" if running == 0 else "🟡")
            url = proj.get("url", "")
            url_str = f"\n   `{url}`" if url else ""
            lines.append(f"{dot} `{pid}` — {proj['name']} ({running}/{total}){url_str}")
        lines.append("\nUso: `/projects <id>` (toggle) · `/projects <id> on|off`")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    pid = args[0].lower()
    if pid not in PROJECTS:
        ids = ", ".join(f"`{k}`" for k in PROJECTS)
        await update.message.reply_text(
            f"⚠️ Projeto `{pid}` não encontrado. Disponíveis: {ids}.",
            parse_mode="Markdown",
        )
        return

    action = args[1].lower() if len(args) > 1 else ""
    if action in ("on", "ligar", "up", "start"):
        want_up = True
    elif action in ("off", "desligar", "down", "stop"):
        want_up = False
    elif not action:
        running, _ = _project_status(pid)
        want_up = running == 0
    else:
        await update.message.reply_text(
            "Uso: `/projects <id>` · `/projects <id> on` · `/projects <id> off`",
            parse_mode="Markdown",
        )
        return

    await update.message.chat.send_action(ChatAction.TYPING)
    result = await _project_set(pid, want_up)
    await send_chunks(update, result)


@master_only
async def cmd_scan(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Força rescan das bibliotecas no Jellyfin e no Plex, e sincroniza listas no Radarr/Sonarr."""
    await update.message.chat.send_action(ChatAction.TYPING)
    results = []

    jf_key = JELLYFIN_API_KEY
    if not jf_key:
        results.append("*Jellyfin:* ⚠️ configure `JELLYFIN_API_KEY` em `.env`")
    else:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    f"http://{LOCAL_IP}:8096/Library/Refresh",
                    headers={"Authorization": f'MediaBrowser Token="{jf_key}"'},
                )
            results.append(
                "*Jellyfin:* ✅ scan iniciado" if resp.status_code in (200, 204)
                else f"*Jellyfin:* ❌ HTTP {resp.status_code}"
            )
        except Exception as e:
            results.append(f"*Jellyfin:* ❌ {e}")

    plex_tok = _get_plex_token()
    if not plex_tok:
        results.append("*Plex:* ⚠️ configure `PLEX_TOKEN` em `.env` (ou verifique se o container está rodando)")
    else:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(
                    "http://localhost:32400/library/sections/all/refresh",
                    params={"X-Plex-Token": plex_tok},
                )
            results.append(
                "*Plex:* ✅ scan iniciado" if resp.status_code in (200, 204)
                else f"*Plex:* ❌ HTTP {resp.status_code}"
            )
        except Exception as e:
            results.append(f"*Plex:* ❌ {e}")

    for svc_name, port, svc_id in (("Radarr", 7878, "radarr"), ("Sonarr", 8989, "sonarr")):
        key = _get_arr_key(svc_id)
        if not key:
            results.append(f"*{svc_name}:* ⚠️ chave API não encontrada em `config/{svc_id}/config.xml`")
        else:
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    resp = await client.post(
                        f"http://localhost:{port}/api/v3/command",
                        json={"name": "ImportListSync"},
                        headers={"X-Api-Key": key},
                    )
                results.append(
                    f"*{svc_name}:* ✅ sync de listas iniciado" if resp.status_code in (200, 201)
                    else f"*{svc_name}:* ❌ HTTP {resp.status_code}"
                )
            except Exception as e:
                results.append(f"*{svc_name}:* ❌ {e}")

    await update.message.reply_text("\n".join(results), parse_mode="Markdown")


@master_only
async def cmd_legendas(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Dispara busca de legendas para tudo que está na fila 'wanted' do Bazarr."""
    await update.message.chat.send_action(ChatAction.TYPING)
    key = _get_bazarr_key()
    if not key:
        await update.message.reply_text(
            "⚠️ Chave do Bazarr não encontrada.\n"
            "Adiciona `BAZARR_API_KEY=<chave>` em `.env` ou verifica "
            "`config/bazarr/config/config.yaml`.",
            parse_mode="Markdown",
        )
        return

    results = []
    async with httpx.AsyncClient(timeout=30) as client:
        for task, label in (
            ("wanted_search_missing_subtitles_movies",  "filmes"),
            ("wanted_search_missing_subtitles_series",  "séries"),
        ):
            try:
                resp = await client.post(
                    "http://localhost:6767/api/system/tasks",
                    params={"taskid": task},
                    headers={"X-API-KEY": key},
                )
                results.append(
                    f"✅ busca de legendas para {label} iniciada"
                    if resp.status_code in (200, 204)
                    else f"❌ {label}: HTTP {resp.status_code} — verifique o task ID"
                )
            except Exception as e:
                results.append(f"❌ {label}: {e}")

    await update.message.reply_text("\n".join(results), parse_mode="Markdown")


@master_only
async def cmd_model(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Troca o modelo Claude usado pelos CONVIDADOS. O master sempre usa o
    modelo padrão do CLI (sem --model)."""
    global GUEST_MODEL
    novo = " ".join(ctx.args).strip().lower() if ctx.args else ""
    if not novo:
        await update.message.reply_text(
            f"🤖 Modelo dos convidados: `{GUEST_MODEL}`\n"
            f"Trocar: /model haiku · /model sonnet · /model opus\n"
            f"_(o master sempre usa o modelo padrão do Claude CLI)_",
            parse_mode="Markdown",
        )
        return
    if novo not in GUEST_MODELS:
        await update.message.reply_text(
            f"⚠️ Modelo inválido: `{novo}`. Use: {', '.join(GUEST_MODELS)}.",
            parse_mode="Markdown",
        )
        return
    anterior, GUEST_MODEL = GUEST_MODEL, novo
    try:
        _persist_env_var("GUEST_MODEL", GUEST_MODEL)  # sobrevive a restart
    except OSError as e:
        await update.message.reply_text(
            f"⚠️ Troquei pra `{GUEST_MODEL}` em memória, mas falhei ao salvar no .env ({e}). "
            f"Volta pro anterior no próximo restart.",
            parse_mode="Markdown",
        )
        return
    await update.message.reply_text(
        f"✅ Modelo dos convidados: `{anterior}` → `{GUEST_MODEL}`",
        parse_mode="Markdown",
    )


@master_only
async def cmd_claude(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Ativa/desativa o Claude como respondedor. Master pode forçar com 'claude' na
    mensagem mesmo quando desativado. Convidado sempre segue a config."""
    global CLAUDE_ENABLED
    arg = " ".join(ctx.args).strip().lower() if ctx.args else ""
    if arg in ("on", "ativar", "ligar"):
        CLAUDE_ENABLED = True
    elif arg in ("off", "desativar", "desligar"):
        CLAUDE_ENABLED = False
    elif not arg:
        CLAUDE_ENABLED = not CLAUDE_ENABLED
    else:
        await update.message.reply_text(
            "Uso: /claude · /claude on · /claude off", parse_mode="Markdown"
        )
        return
    try:
        _persist_env_var("CLAUDE_ENABLED", "true" if CLAUDE_ENABLED else "false")
    except OSError as e:
        await update.message.reply_text(
            f"⚠️ Troquei em memória mas não salvei no .env: {e}"
        )
        return
    if CLAUDE_ENABLED:
        await update.message.reply_text("✅ Claude *ativado* — roteamento normal.", parse_mode="Markdown")
    else:
        await update.message.reply_text(
            "⛔ Claude *desativado* — tudo vai pro modelo local.\n"
            "_Você ainda pode forçar mandando 'claude' na mensagem._",
            parse_mode="Markdown",
        )


def _fmt_uptime(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, _ = divmod(rem, 60)
    return f"{h}h {m}min" if h else f"{m}min"


@master_only
async def cmd_info(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    sessions = _load_sessions()
    session_count = len(sessions)
    turns_info = []
    for uid_str, v in sessions.items():
        t = v.get("turns", 0) if isinstance(v, dict) else 0
        turns_info.append(f"`{uid_str}`:{t}/{MAX_SESSION_TURNS}")
    turns_str = " · ".join(turns_info) if turns_info else "nenhuma"
    auth_ok, auth_reason = _claude_auth_state()
    auth_str = "✅ autenticado" if auth_ok else f"🔐 desautenticado — {auth_reason}"
    await update.message.reply_text(
        f"👾 *{BOT_NAME}* — assistente do homelab\n\n"
        f"*Modelos*\n"
        f"• Chat local: `{OLLAMA_MODEL}` → {EMOJI_LOCAL}\n"
        f"• Roteador: `{ROUTER_MODEL}` (sem thinking)\n"
        f"• Convidado (Claude): `{GUEST_MODEL}` → {EMOJI_CLAUDE}\n"
        f"• Master (Claude): padrão do CLI → {EMOJI_CLAUDE}\n\n"
        f"*Acesso*\n"
        f"• Masters: {len(MASTER_IDS)} · Convidados: {len(GUEST_IDS)}\n\n"
        f"*Estado*\n"
        f"• Claude: {'✅ ativado' if CLAUDE_ENABLED else '⛔ desativado (master pode forçar com \"claude\")'}\n"
        f"• Auth Claude CLI: {auth_str}\n"
        f"• No ar há: {_fmt_uptime(int(time.time() - _START_TS))}\n"
        f"• Sessões Claude: {session_count} ({turns_str})\n"
        f"• Reset automático: a cada {MAX_SESSION_TURNS} turnos\n"
        f"• Memórias locais: {len(_ollama_history)}\n"
        f"• Whisper: `{WHISPER_SIZE}` ({WHISPER_DEVICE})\n"
        f"• Workspace: `{WORKSPACE}`",
        parse_mode="Markdown",
    )


@master_only
async def cmd_selftest(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Roda a suíte de testes automáticos e reporta o resultado."""
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        r = subprocess.run(
            ["python3", "-m", "pytest", "bot/tests.py", "-v", "--tb=short", "--no-header"],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=60,
        )
        output = (r.stdout + r.stderr).strip()
        # Pega só as últimas linhas se muito grande
        lines = output.splitlines()
        if len(lines) > 40:
            output = "\n".join(lines[-40:])
        status = "✅ Todos os testes passaram." if r.returncode == 0 else "❌ Falhas detectadas."
        await send_chunks(update, f"{status}\n```\n{output}\n```")
    except FileNotFoundError:
        await update.message.reply_text("⚠️ pytest não encontrado. Instale: pip install pytest")
    except Exception as e:
        await update.message.reply_text(f"⚠️ Erro ao rodar testes: {e}")


@master_only
async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    had_session = _clear_session(uid)
    had_hist = _ollama_history.pop(uid, None) is not None
    if had_hist:
        _save_ollama_history()
    if had_session or had_hist:
        await update.message.reply_text("🧹 Seu contexto foi limpo (Claude + modelo local). A próxima mensagem começa do zero.")
    else:
        await update.message.reply_text("✅ Você já não tinha contexto ativo.")


def _net_quality() -> str:
    """Mede latência, download e detecta se está cabeado ou WiFi."""
    import urllib.request, time as _time

    # Interface ativa: prefere cabeado
    iface = None
    iface_type = "desconhecida"
    try:
        for line in subprocess.check_output(["ip", "link"], text=True).splitlines():
            if ": " not in line:
                continue
            name = line.split(": ")[1].split(":")[0].strip("@").split("@")[0]
            if name in ("lo",):
                continue
            state = "UP" if "state UP" in line else "DOWN"
            if state != "UP":
                continue
            if name.startswith("e"):
                iface = name
                iface_type = "Ethernet (cabeado) 🔌"
                break
            if name.startswith("w") and iface is None:
                iface = name
                iface_type = "WiFi 📶"
    except Exception:
        pass

    # IP local da interface ativa
    local_ip = "?"
    if iface:
        try:
            out = subprocess.check_output(["ip", "-4", "addr", "show", iface], text=True)
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            if m:
                local_ip = m.group(1)
        except Exception:
            pass

    # Velocidade do link físico
    link_speed = "?"
    if iface:
        try:
            link_speed = open(f"/sys/class/net/{iface}/speed").read().strip() + " Mbps"
        except Exception:
            pass

    # Latência via ping
    latency = "?"
    loss = "?"
    try:
        out = subprocess.check_output(
            ["ping", "-c", "4", "-W", "2", "8.8.8.8"], text=True, timeout=10
        )
        for line in out.splitlines():
            if "rtt min" in line:
                avg = line.split("/")[4]
                latency = f"{float(avg):.1f} ms"
            if "packet loss" in line:
                loss = line.split("%")[0].split()[-1] + "%"
    except Exception:
        pass

    # Download via Cloudflare
    dl_speed = "?"
    try:
        req = urllib.request.Request(
            "https://speed.cloudflare.com/__down?bytes=20000000",
            headers={"User-Agent": "curl/8.0"},
        )
        t0 = _time.monotonic()
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        elapsed = _time.monotonic() - t0
        mbps = (len(data) * 8) / elapsed / 1_000_000
        dl_speed = f"{mbps:.0f} Mbps (~{len(data)/1024/1024:.0f} MB em {elapsed:.1f}s)"
    except Exception:
        pass

    # Upload via Cloudflare
    ul_speed = "?"
    try:
        payload = os.urandom(10 * 1024 * 1024)  # 10 MB aleatórios
        req = urllib.request.Request(
            "https://speed.cloudflare.com/__up",
            data=payload,
            method="POST",
            headers={"User-Agent": "curl/8.0", "Content-Type": "application/octet-stream"},
        )
        t0 = _time.monotonic()
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
        elapsed = _time.monotonic() - t0
        mbps = (len(payload) * 8) / elapsed / 1_000_000
        ul_speed = f"{mbps:.0f} Mbps (~{len(payload)/1024/1024:.0f} MB em {elapsed:.1f}s)"
    except Exception:
        pass

    return (
        f"🌐 *Qualidade da rede*\n\n"
        f"*Conexão:* {iface_type}\n"
        f"*Interface:* `{iface or 'N/A'}` — {link_speed}\n"
        f"*IP local:* `{local_ip}`\n\n"
        f"*Latência:* {latency} | Perda: {loss}\n"
        f"*Download:* {dl_speed}\n"
        f"*Upload:* {ul_speed}"
    )


@master_only
async def cmd_rede(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    result = await asyncio.to_thread(_net_quality)
    await update.message.reply_text(result, parse_mode="Markdown")


@auth
async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    guest = is_guest(update.effective_user.id)
    if guest:
        await notify_masters(ctx, update.effective_user, text)
    await update.message.chat.send_action(ChatAction.TYPING)
    await route_and_reply(update, text, guest=guest)


@auth
async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)

    voice = update.message.voice or update.message.audio
    if not voice:
        return

    tg_file = await ctx.bot.get_file(voice.file_id)

    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        await tg_file.download_to_drive(tmp_path)
        text = await asyncio.to_thread(transcribe_sync, tmp_path)
    except Exception as e:
        logger.error(f"Whisper error: {e}")
        await update.message.reply_text(f"⚠️ Erro na transcrição: {e}")
        return
    finally:
        os.unlink(tmp_path)

    if not text:
        await update.message.reply_text("⚠️ Não consegui transcrever o áudio.")
        return

    await update.message.reply_text(f"🎤 _{text}_", parse_mode="Markdown")
    guest = is_guest(update.effective_user.id)
    if guest:
        await notify_masters(ctx, update.effective_user, f"🎤 {text}")
    await update.message.chat.send_action(ChatAction.TYPING)
    await route_and_reply(update, text, guest=guest)


# ─── Main ────────────────────────────────────────────────────────────────────

def load_whisper(size: str) -> WhisperModel:
    """Tenta GPU (CUDA); cai para CPU se driver/libs indisponíveis.

    Em GPUs Pascal (ex.: GTX 1050 Ti, CC 6.1) float16/int8_float16 não têm
    compute eficiente; int8 (DP4A) é acelerado e cabe nos 4GB de VRAM.
    Tentamos do mais rápido/moderno ao mais compatível antes de cair pra CPU.
    """
    global WHISPER_DEVICE
    # Evita travar todo o polling do Telegram tentando inicializar CUDA quando
    # o driver NVIDIA está quebrado/incompatível. nvidia-smi valida NVML e retorna
    # rapidamente; se falhar, carregamos o modelo diretamente na CPU.
    cuda_ok = False
    try:
        probe = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        cuda_ok = probe.returncode == 0
        if not cuda_ok:
            logger.warning(f"CUDA indisponível; Whisper usará CPU ({probe.stderr.strip()})")
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.warning(f"CUDA indisponível; Whisper usará CPU ({e})")

    compute_types = ("float16", "int8_float16", "int8", "float32") if cuda_ok else ()
    for compute_type in compute_types:
        try:
            model = WhisperModel(
                size, device="cuda", compute_type=compute_type, local_files_only=True,
            )
            logger.info(f"Whisper rodando na GPU (CUDA, {compute_type})")
            WHISPER_DEVICE = f"GPU {compute_type}"
            return model
        except Exception as e:
            logger.info(f"GPU com {compute_type} indisponível para Whisper ({e})")
    logger.info("Caindo para CPU (int8)")
    WHISPER_DEVICE = "CPU int8"
    return WhisperModel(
        size, device="cpu", compute_type="int8", local_files_only=True,
    )


async def on_startup(app: Application):
    global WHISPER_MODEL
    _load_ollama_history()
    # Menu padrão (convidados/não autorizados): só o mínimo.
    guest_cmds = [
        BotCommand("id",    "mostra seu ID do Telegram"),
        BotCommand("help",  "ajuda"),
    ]
    # Menu completo só nos chats dos masters.
    master_cmds = [
        BotCommand("status",   "status dos containers"),
        BotCommand("logs",     "logs de um serviço"),
        BotCommand("restart",  "reinicia um serviço"),
        BotCommand("banco",    "liga/desliga o PostgreSQL de testes"),
        BotCommand("links",    "endereços dos serviços"),
        BotCommand("projects", "ligar/desligar projetos pessoais"),
        BotCommand("scan",     "rescan Jellyfin/Plex + sync listas Radarr/Sonarr"),
        BotCommand("legendas", "busca legendas wanted (Bazarr)"),
        BotCommand("rede",     "mede internet e detecta cabo/WiFi"),
        BotCommand("claude",   "ativa/desativa o Claude"),
        BotCommand("model",    "modelo dos convidados (haiku/sonnet)"),
        BotCommand("info",     "detalhes do bot"),
        BotCommand("selftest", "roda os testes automáticos do bot"),
        BotCommand("reset",    "limpa sua sessão do Claude"),
        BotCommand("allow",    "libera um convidado <id>"),
        BotCommand("deny",     "remove um convidado <id>"),
        BotCommand("reboot",   "reinicia o bot"),
        BotCommand("id",       "mostra seu ID do Telegram"),
        BotCommand("help",     "comandos de configuração"),
        BotCommand("ajuda",   "exemplos de mensagens"),
    ]
    try:
        await app.bot.set_my_commands(guest_cmds)
        for mid in MASTER_IDS:
            await app.bot.set_my_commands(master_cmds, scope=BotCommandScopeChat(chat_id=mid))
    except Exception as e:
        logger.warning(f"Falha ao registrar comandos: {e}")
    logger.info(f"Carregando modelo Whisper ({WHISPER_SIZE})...")
    WHISPER_MODEL = await asyncio.to_thread(load_whisper, WHISPER_SIZE)
    logger.info("Verificando modelo Ollama...")
    await ensure_model_pulled()

    ok, reason = _claude_auth_state()
    if ok:
        logger.info(f"Claude CLI autenticado ({reason})")
    else:
        await alert_auth_broken(app.bot, reason)
    if app.job_queue:
        app.job_queue.run_repeating(check_claude_auth, interval=1800, first=1800)
    else:
        logger.warning("Sem job_queue: checagem periódica de auth do Claude desativada")

    logger.info("Bot pronto")


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(on_startup).build()

    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("status",   cmd_status))
    app.add_handler(CommandHandler("logs",     cmd_logs))
    app.add_handler(CommandHandler("restart",  cmd_restart))
    app.add_handler(CommandHandler("banco",    cmd_banco))
    app.add_handler(CommandHandler("links",    cmd_links))
    app.add_handler(CommandHandler("projects", cmd_projects))
    app.add_handler(CommandHandler("scan",     cmd_scan))
    app.add_handler(CommandHandler("legendas", cmd_legendas))
    app.add_handler(CommandHandler("model",   cmd_model))
    app.add_handler(CommandHandler("claude",  cmd_claude))
    app.add_handler(CommandHandler("info",    cmd_info))
    app.add_handler(CommandHandler("selftest", cmd_selftest))
    app.add_handler(CommandHandler("reset",    cmd_reset))
    app.add_handler(CommandHandler("allow",   cmd_allow))
    app.add_handler(CommandHandler("deny",    cmd_deny))
    app.add_handler(CommandHandler("reboot",  cmd_reboot))
    app.add_handler(CommandHandler("rede",    cmd_rede))
    app.add_handler(CommandHandler("remote",  cmd_remote))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("ajuda",   cmd_ajuda))
    app.add_handler(CommandHandler("id",      cmd_id))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))

    logger.info(f"Bot iniciado | modelo={OLLAMA_MODEL} | autorizados={sorted(ALLOWED_USER_IDS) or 'NENHUM (bloqueado)'}")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
