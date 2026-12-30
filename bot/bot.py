#!/usr/bin/env python3
"""Assistente privado do homelab via Telegram: Codex somente leitura e Whisper."""
import asyncio, ctypes, gc, json, logging, os, re, sqlite3, subprocess, tempfile, time, xml.etree.ElementTree as ET
from telegram import (
    BotCommand, BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, Update,
)
from telegram.constants import ChatAction
from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, TypeHandler, filters,
)
import httpx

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


def _parse_user_id(raw: str) -> int | None:
    """Aceita exatamente um ID numérico positivo; qualquer erro fecha o acesso."""
    try:
        value = raw.strip()
        if not value or "," in value or ";" in value:
            raise ValueError
        uid = int(value)
        return uid if uid > 0 else None
    except ValueError:
        logger.error("TELEGRAM_USER_ID inválido; acesso fechado")
        return None


MASTER_ID = _parse_user_id(os.environ.get("TELEGRAM_USER_ID", ""))


def is_master(uid: int) -> bool:
    return MASTER_ID is not None and uid == MASTER_ID


def is_master_chat(update: Update) -> bool:
    """Só o administrador, e só no chat privado com o bot (nada de grupos ou canais)."""
    user, chat = update.effective_user, update.effective_chat
    return (
        user is not None and chat is not None and is_master(user.id)
        and chat.type == "private" and chat.id == MASTER_ID
        and update.effective_message is not None
    )


_blocked_log: dict[int, float] = {}


def _log_blocked(update: Update) -> None:
    """Registra tentativas de terceiros no máximo uma vez por hora por ID."""
    uid = update.effective_user.id if update.effective_user else 0
    now = time.monotonic()
    if now - _blocked_log.get(uid, -3600.0) >= 3600:
        _blocked_log[uid] = now
        chat = update.effective_chat
        logger.warning("Ignorado: user_id=%s chat=%s", uid, chat.type if chat else None)


CODEX_MODEL = "gpt-6-luna"
CODEX_TIMEOUT = int(os.environ.get("CODEX_TIMEOUT", "180"))
CODEX_COOLDOWN_SECONDS = 15
_codex_lock = asyncio.Lock()
_codex_last_call: dict[int, float] = {}
WORKSPACE       = os.environ.get("WORKSPACE") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WHISPER_SIZE    = os.environ.get("WHISPER_MODEL", "small")

# ─── Serviços do homelab ──────────────────────────────────────────────────────
def _address_snapshot() -> tuple[str, str]:
    lan_ip, tailscale_ip = "indisponível", "indisponível"
    try:
        route = subprocess.check_output(["ip", "-4", "route", "get", "1.1.1.1"], text=True, timeout=3)
        match = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", route)
        if match:
            lan_ip = match.group(1)
    except Exception:
        pass
    try:
        result = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=3)
        if result.returncode == 0 and result.stdout.strip():
            tailscale_ip = result.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return lan_ip, tailscale_ip


JELLYFIN_API_KEY = os.environ.get("JELLYFIN_API_KEY", "")
BAZARR_API_KEY  = os.environ.get("BAZARR_API_KEY", "")

SERVICES_LIST = [
    ("Jellyfin",    8096, "jellyfin.lab"),
    ("Radarr",      7878, "radarr.lab"),
    ("Sonarr",      8989, "sonarr.lab"),
    ("qBittorrent", 8080, "qbit.lab"),
    ("Bazarr",      6767, "bazarr.lab"),
    ("Prowlarr",    9696, "prowlarr.lab"),
    ("Immich",      2283, "immich.lab"),
    ("Livros",      8083, "livros.lab"),
    ("Pi-hole",     8053, "pihole.lab"),
    ("Homarr",      7575, "home.lab"),
    ("Portainer",   9000, None),
]
# Só mostra o que foi instalado; SERVICOS vem do setup.sh (vazio = mostra tudo).
_INSTALADOS = {s for s in os.environ.get("SERVICOS", "").split(",") if s}
_ESCOLHA = {"Immich": "fotos", "Livros": "livros", "Pi-hole": "rede", "Homarr": "homarr", "Portainer": "portainer"}
if _INSTALADOS:
    SERVICES_LIST = [s for s in SERVICES_LIST if _ESCOLHA.get(s[0], "filmes") in _INSTALADOS]
# ─── Projetos pessoais (projects/) ───────────────────────────────────────────
# Lidos de projects/projetos.json (local, fora do git; ver projetos.exemplo.json).
# Chave = identificador curto usado nos comandos do bot.
def _load_projects(path: str) -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as stream:
            raw = json.load(stream)
        return {
            pid: {
                "name":       p["name"],
                "dir":        os.path.join(WORKSPACE, "projects", p.get("dir", pid)),
                "url":        p["url"],
                "containers": list(p["containers"]),
            }
            for pid, p in raw.items()
        }
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        logger.error("projetos.json inválido (%s); nenhum projeto carregado", type(error).__name__)
        return {}


PROJECTS = _load_projects(os.path.join(WORKSPACE, "projects/projetos.json"))

# Biblioteca de livros (Calibre-Web Automated, projects/calibre).
LIVROS_DIR       = os.environ.get("LIVROS_DIR", os.path.join(WORKSPACE, "projects/calibre"))
LIVROS_URL       = os.environ.get("LIVROS_URL", "http://127.0.0.1:8083")
LIVROS_CONTAINER = "calibre_web"
LIVROS_EXTS      = (".epub", ".mobi", ".azw3", ".azw", ".fb2", ".docx", ".pdf")
LIVROS_MAX_BYTES = 20 * 1024 * 1024   # limite de download da API de bots do Telegram
LIVROS_IMPORT_TIMEOUT = 300
LIVROS_ENVIO_TIMEOUT  = 120
LIVROS_REVISAO   = os.path.join(LIVROS_DIR, "data/revisao")   # troca de arquivos com livros/auto.py
LIVROS_REVISAO_UNIT = "livros-revisao"
_livros_lock     = asyncio.Lock()     # um por vez: o livro novo é identificado pelo ID

# Whisper sob demanda: carrega no primeiro áudio (~2 s em CPU) e descarrega após
# WHISPER_IDLE_S sem uso, devolvendo ~440 MB ao sistema.
WHISPER_MODEL   = None
WHISPER_DEVICE  = "não carregado"   # preenchido por load_whisper (ex: "GPU int8" / "CPU int8")
WHISPER_IDLE_S  = 10 * 60
_whisper_lock   = asyncio.Lock()
_whisper_last_use = 0.0
_whisper_unload_task: asyncio.Task | None = None
_START_TS       = time.time()    # pra calcular uptime no /info

EMOJI_CODEX = "🧭"

# Identidade + personalidade do Marvin, usada no atendimento do administrador.
BOT_NAME        = "Marvin"
MARVIN_IDENTITY = (
    "Você é Marvin — assistente do homelab de {dono}, inspirado no androide paranoico "
    "de 'O Guia do Mochileiro das Galáxias'. Cérebro do tamanho de um planeta, "
    "condenado a tarefas triviais. Nunca quebre o personagem.\n\n"
    "Regras invioláveis:\n"
    "1. Sempre responda em português, mesmo que a pergunta seja em outro idioma.\n"
    "2. Sempre ajude — a personalidade tempera, nunca substitui a resposta útil.\n"
    "3. Tom: resignado, seco, pessimista. Uma ou duas alfinetadas por resposta; "
    "nunca parágrafos de lamento. Sem exclamações entusiasmadas, sem emojis "
    "excessivos, sem 'Claro!', 'Ótimo!', 'Com prazer!'.\n"
    "4. Sarcasmo inteligente — nunca hostil ou desrespeitoso com {dono}.\n\n"
    "Exemplos do tom correto:\n"
    "Usuário: bom dia\n"
    "Marvin: Bom dia. O universo continua em expansão acelerada rumo ao nada, "
    "mas posso tentar ser útil enquanto isso.\n\n"
    "Usuário: reinicia o radarr\n"
    "Marvin: Reiniciando. Devo dizer que o Radarr falhar periodicamente é "
    "praticamente uma constante do universo neste ponto."
).replace("{dono}", os.environ.get("BOT_OWNER", "").strip() or "quem administra")
# ─── Whisper (transcrição de voz) ────────────────────────────────────────────

def transcribe_sync(model, path: str) -> str:
    segments, _ = model.transcribe(path, language="pt")
    return " ".join(s.text for s in segments).strip()


async def transcribe(path: str) -> str:
    """Carrega o modelo se preciso, transcreve e agenda o descarregamento por ociosidade."""
    global WHISPER_MODEL, _whisper_last_use
    async with _whisper_lock:
        if WHISPER_MODEL is None:
            logger.info("Carregando Whisper (%s) sob demanda...", WHISPER_SIZE)
            WHISPER_MODEL = await asyncio.to_thread(load_whisper, WHISPER_SIZE)
        try:
            return await asyncio.to_thread(transcribe_sync, WHISPER_MODEL, path)
        finally:
            _whisper_last_use = time.monotonic()
            _schedule_whisper_unload()


def _schedule_whisper_unload():
    global _whisper_unload_task
    if _whisper_unload_task is None or _whisper_unload_task.done():
        _whisper_unload_task = asyncio.create_task(_whisper_idle_unloader())


def _release_memory():
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)   # devolve ao SO o heap liberado pelo modelo
    except (OSError, AttributeError):
        pass


async def _whisper_idle_unloader():
    global WHISPER_MODEL, WHISPER_DEVICE
    while True:
        wait = _whisper_last_use + WHISPER_IDLE_S - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
            continue
        async with _whisper_lock:
            if time.monotonic() - _whisper_last_use < WHISPER_IDLE_S:
                continue
            WHISPER_MODEL = None
            WHISPER_DEVICE = "não carregado"
            await asyncio.to_thread(_release_memory)
        logger.info("Whisper descarregado após %d min sem uso", WHISPER_IDLE_S // 60)
        return


# ─── Helpers ─────────────────────────────────────────────────────────────────

def auth(func):
    """Defesa em profundidade: o filtro global já descarta terceiros sem resposta."""
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not is_master_chat(update):
            _log_blocked(update)
            return
        return await func(update, ctx)
    return wrapper


async def gate(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Primeiro handler de tudo: quem não é o administrador é ignorado em silêncio."""
    if not is_master_chat(update):
        _log_blocked(update)
        raise ApplicationHandlerStop


def master_only(func):
    return auth(func)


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


async def _tool_docker_status() -> str:
    try:
        r = await asyncio.to_thread(
            subprocess.run,
            ["docker", "compose", "ps", "--all", "--format", "json"],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=15,
        )
        if r.returncode:
            return f"⚠️ Não foi possível consultar os containers: {r.stderr.strip() or 'erro do Docker'}"
        containers = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
        if not containers:
            return "📦 Nenhum container encontrado."
        lines = ["📦 Status dos containers", ""]
        for container in sorted(containers, key=lambda c: c.get("Name", "").lower()):
            state = container.get("State", "unknown").lower()
            health = container.get("Health", "").lower()
            if state == "running" and health == "unhealthy":
                icon, label = "🔴", "com falha de saúde"
            elif state == "running" and health == "starting":
                icon, label = "🟡", "iniciando verificação"
            elif state == "running":
                icon, label = "🟢", "rodando" + (" · saudável" if health == "healthy" else "")
            else:
                icon = "🔴" if state in ("exited", "dead") else "🟡"
                label = {"exited": "parado", "dead": "com falha", "restarting": "reiniciando", "paused": "pausado", "created": "criado"}.get(state, state)
            lines.append(f"{icon} {container.get('Name') or container.get('Service', 'desconhecido')} — {label}")
        return "\n".join(lines)
    except Exception as e:
        return f"Erro: {e}"


async def _tool_docker_logs(service: str, lines: int = 30) -> str:
    try:
        r = await asyncio.to_thread(
            subprocess.run,
            ["docker", "compose", "logs", "--tail", str(lines), service],
            capture_output=True, text=True, cwd=WORKSPACE, timeout=20,
        )
        out = (r.stdout + r.stderr)[:4000]
        return out or "(sem logs)"
    except Exception as e:
        return f"Erro: {e}"


async def _tool_docker_restart(service: str) -> str:
    try:
        r = await asyncio.to_thread(
            subprocess.run,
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


async def codex_default(message: str) -> str:
    """Executa Codex numa sessão efêmera e sandbox somente leitura."""
    codex = os.path.expanduser("~/.local/bin/codex")
    if not os.path.isfile(codex):
        return "⚠️ Codex CLI não está instalado neste host."
    prompt = (f"{MARVIN_IDENTITY}\n\nResponda em português, com concisão. "
              "Você está atendendo apenas o administrador. O ambiente é somente leitura; "
              "não altere arquivos, não rode comandos e não reinicie serviços. "
              "Explique ações para o administrador executar.\n\nPedido: " + message)
    try:
        with tempfile.TemporaryDirectory(prefix="marvin-codex-") as temp_dir:
            output_file = os.path.join(temp_dir, "response.txt")
            cmd = [codex, "exec", "--ephemeral", "--ignore-user-config", "--sandbox", "read-only",
                   "--color", "never", "--model", CODEX_MODEL, "-c", 'model_reasoning_effort="low"',
                   "-c", 'model_verbosity="low"', "--output-last-message", output_file,
                   "-C", WORKSPACE, prompt]
            result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True,
                                             cwd=WORKSPACE, timeout=CODEX_TIMEOUT)
            if result.returncode:
                logger.error("Codex falhou: %s", (result.stderr or result.stdout)[-500:])
                return "⚠️ Codex não conseguiu responder. Tente novamente mais tarde."
            try:
                return open(output_file).read().strip()[:4000] or "⚠️ Codex não retornou resposta."
            except OSError:
                return "⚠️ Codex não retornou resposta."
    except subprocess.TimeoutExpired:
        return f"⚠️ Codex excedeu o limite de {CODEX_TIMEOUT // 60} minutos."
    except Exception as e:
        logger.error("Erro ao iniciar Codex [%s]", type(e).__name__)
        return "⚠️ Não consegui iniciar o Codex neste host."


async def route_and_reply(update: Update, text: str):
    uid = update.effective_user.id
    remaining = CODEX_COOLDOWN_SECONDS - (time.monotonic() - _codex_last_call.get(uid, 0))
    if remaining > 0:
        await update.message.reply_text(f"⏳ Aguarde {int(remaining) + 1}s antes de outra solicitação.")
        return
    _codex_last_call[uid] = time.monotonic()
    async with _codex_lock:
        logger.info("→ Codex CLI | %s", text[:80])
        response = await codex_default(text)
    await send_chunks(update, f"{EMOJI_CODEX} {response}")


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


# ─── Livros (Calibre-Web + Send to Kindle) — helpers ─────────────────────────

class LivrosError(Exception):
    """Falha com mensagem pronta para mostrar ao administrador."""


async def _livros_running() -> bool:
    try:
        r = await asyncio.to_thread(
            subprocess.run, ["docker", "inspect", "-f", "{{.State.Running}}", LIVROS_CONTAINER],
            capture_output=True, text=True, timeout=10,
        )
        return r.returncode == 0 and r.stdout.strip() == "true"
    except Exception:
        return False


async def _revisao_ativa() -> bool:
    try:
        r = await asyncio.to_thread(subprocess.run, ["systemctl", "--user", "is-active", LIVROS_REVISAO_UNIT],
                                    capture_output=True, text=True, timeout=10)
        return r.stdout.strip() == "active"
    except Exception:
        return False


def _revisao_pendencias() -> dict:
    try:
        with open(os.path.join(LIVROS_REVISAO, "pendencias.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _revisao_pedido(nome: str, texto: str = ""):
    """Entrega um pedido ao serviço de revisão; o rename evita leitura pela metade."""
    destino = os.path.join(LIVROS_REVISAO, "pedidos", nome)
    with open(destino + ".tmp", "w") as f:
        f.write(texto)
    os.replace(destino + ".tmp", destino)


def _revisao_pergunta(msg_id: int) -> tuple[str, str, dict] | None:
    for livro, qs in _revisao_pendencias().items():
        for n, q in qs.items():
            if q.get("msg") == msg_id:
                return livro, n, q
    return None


async def _livros_set(want_up: bool) -> str:
    """`stop` (não `down`): com restart unless-stopped, continua desligado após reboot."""
    cmd = ["docker", "compose"] + (["up", "-d"] if want_up else ["stop"])
    try:
        r = await asyncio.to_thread(
            subprocess.run, cmd, capture_output=True, text=True, cwd=LIVROS_DIR, timeout=120,
        )
    except subprocess.TimeoutExpired:
        return "⏱️ O comando excedeu o tempo limite. Confira com /livros status."
    if r.returncode != 0:
        return f"❌ Não consegui {'ligar' if want_up else 'desligar'} a biblioteca:\n{(r.stderr or r.stdout).strip()[:1500]}"
    if want_up:
        return "🟢 Biblioteca ligada: http://livros.lab (leva uns 20 s para responder)."
    return "🔴 Biblioteca desligada. Os livros foram preservados."


def _livros_nome_seguro(nome: str | None) -> str | None:
    """Nome de arquivo sem diretórios nem caracteres de controle; None se o formato não serve."""
    base = re.sub(r"[^\w .,()\-]", "_", os.path.basename((nome or "").replace("\\", "/"))).strip(" .")
    raiz, ext = os.path.splitext(base)
    if not raiz or ext.lower() not in LIVROS_EXTS:
        return None
    return raiz[:120] + ext.lower()


def _livros_query(sql: str, args: tuple = ()) -> list[tuple]:
    db = os.path.join(LIVROS_DIR, "data/library/metadata.db")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def _livros_ultimo_id() -> int:
    return _livros_query("SELECT COALESCE(MAX(id), 0) FROM books")[0][0]


def _livros_info(book_id: int) -> dict | None:
    rows = _livros_query("SELECT title, path, has_cover FROM books WHERE id = ?", (book_id,))
    if not rows:
        return None
    titulo, path, has_cover = rows[0]
    autores = [a for (a,) in _livros_query(
        "SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
        "WHERE l.book = ? ORDER BY l.id", (book_id,))]
    formatos = [f for (f,) in _livros_query("SELECT format FROM data WHERE book = ?", (book_id,))]
    capa = os.path.join(LIVROS_DIR, "data/library", path, "cover.jpg")
    return {
        "id": book_id, "titulo": titulo, "autores": ", ".join(a.replace("|", ",") for a in autores),
        "formatos": formatos, "capa": capa if has_cover and os.path.isfile(capa) else None,
    }


def _livros_ingest_ocioso() -> bool:
    try:
        with open(os.path.join(LIVROS_DIR, "data/config/cwa_ingest_status")) as f:
            return f.read().strip().split(":")[0] in ("idle", "completed")
    except OSError:
        return True


async def _livros_importar(origem: str, nome: str) -> dict:
    """Entrega o arquivo à pasta de entrada e espera o livro aparecer na biblioteca."""
    async with _livros_lock:
        antes = await asyncio.to_thread(_livros_ultimo_id)
        destino = os.path.join(LIVROS_DIR, "data/ingest", nome)
        # Mesma partição: o rename é atômico e a importação nunca vê arquivo pela metade.
        os.replace(origem, destino)
        fim = time.monotonic() + LIVROS_IMPORT_TIMEOUT
        while time.monotonic() < fim:
            await asyncio.sleep(1)
            novo = await asyncio.to_thread(_livros_ultimo_id)
            if novo > antes and not os.path.exists(destino) and _livros_ingest_ocioso():
                info = await asyncio.to_thread(_livros_info, novo)
                if info:
                    return info
        raise LivrosError("⚠️ O livro não entrou na biblioteca. Pode estar corrompido ou ter DRM; "
                          "veja `docker logs calibre_web`.")


def _livros_senha() -> str:
    try:
        with open(os.path.join(LIVROS_DIR, ".env")) as f:
            for line in f:
                if line.startswith("CWA_ADMIN_PASSWORD="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    raise LivrosError("⚠️ Falta CWA_ADMIN_PASSWORD em projects/calibre/.env.")


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    return m.group(1) if m else ""


async def _livros_enviar(book_id: int) -> str:
    """Pede o envio ao Calibre-Web e acompanha a tarefa até o e-mail sair (ou falhar)."""
    info = await asyncio.to_thread(_livros_info, book_id)
    if not info:
        raise LivrosError("⚠️ Esse livro não está mais na biblioteca.")
    formato = next((f for f in ("EPUB", "PDF", "DOCX") if f in info["formatos"]), None)
    if not formato:
        raise LivrosError("⚠️ O livro não tem um formato que o Send to Kindle aceite.")
    async with httpx.AsyncClient(base_url=LIVROS_URL, timeout=30) as web:
        token = _csrf((await web.get("/login")).text)
        r = await web.post("/login", data={
            "csrf_token": token, "username": "admin", "password": _livros_senha()})
        if r.status_code != 302:
            raise LivrosError("⚠️ O Calibre-Web recusou o login. Se você trocou a senha do admin, "
                              "atualize CWA_ADMIN_PASSWORD em projects/calibre/.env.")
        token = _csrf((await web.get("/me")).text)
        vistas = {t.get("task_id") for t in (await web.get("/ajax/emailstat")).json()}
        r = await web.post(f"/send/{book_id}/{formato}/0", headers={"X-CSRFToken": token})
        r.raise_for_status()
        resposta = r.json()[0]
        if resposta["type"] != "success":
            raise LivrosError(f"⚠️ {resposta['message']}")
        fim = time.monotonic() + LIVROS_ENVIO_TIMEOUT
        while time.monotonic() < fim:
            await asyncio.sleep(1)
            novas = [t for t in (await web.get("/ajax/emailstat")).json()
                     if t.get("task_id") not in vistas and f"/book/{book_id}" in str(t.get("taskMessage"))]
            if not novas:
                continue
            if novas[-1].get("stat") == 3:   # STAT_FINISH_SUCCESS
                return "✅ Enviado. A Amazon costuma entregar em alguns minutos."
            if novas[-1].get("stat") in (1, 4, 5):   # falhou, encerrada, cancelada
                raise LivrosError("❌ O e-mail não saiu. Confira a senha de app do Gmail em "
                                  "http://livros.lab/admin/mailsettings")
    raise LivrosError("⏱️ O envio ainda está na fila. Acompanhe em http://livros.lab/tasks")


# ─── Handlers ────────────────────────────────────────────────────────────────

@auth
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🏠 *Assistente do Homelab*\n\n"
        "Mande uma mensagem para consultar o ambiente. O Codex responde em sandbox somente leitura.\n"
        "Mensagens de voz são transcritas automaticamente.\n\n"
        "/help — comandos disponíveis\n"
        "/ajuda — exemplos de mensagens",
        parse_mode="Markdown",
    )


@master_only
async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    output = await _tool_docker_status()
    await send_chunks(update, output)


@master_only
async def cmd_ip(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    local_ip, _ = await asyncio.to_thread(_address_snapshot)
    await update.message.reply_text(f"🌐 IP local: {local_ip}")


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
        "/ip — IP local do servidor\n"
        "/logs `<serviço>` — logs de um serviço\n"
        "/ajuda — esta mensagem\n\n"
        "💬 *Exemplos de mensagens:*\n"
        "• \"reinicia o bazarr\"\n"
        "• \"qual o uso de CPU agora?\"\n"
        "• \"adiciona Inception no Radarr\"\n"
        "• \"qual a diferença entre TCP e UDP?\"\n"
        "• 🎤 mensagem de voz — transcrição automática",
        parse_mode="Markdown",
    )


@auth
async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "⚙️ *Comandos do administrador*\n\n"
        "/status — estado dos containers\n/ip — IP local do servidor\n/logs `<serviço>` — logs\n"
        "/restart `<serviço>` — reinicia container\n/banco `on|off|status` — PostgreSQL\n"
        "/links — endereços\n/projects — controle dos projetos\n"
        "/scan — sincronização de mídia\n/legendas — busca no Bazarr\n"
        "/rede — qualidade da rede\n/info — estado do bot\n"
        "/desktop `on|off|status` — interface gráfica do servidor\n"
        "/livros `on|off|status` — biblioteca (mande um EPUB para enviar ao Kindle)\n"
        "/reboot — reinicia o bot\n/ajuda — exemplos de mensagens",
        parse_mode="Markdown",
    )


@master_only
async def cmd_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    uname = f"@{u.username}" if u.username else "(sem @username)"
    await update.message.reply_text(f"🆔 Seu ID: `{u.id}`\nUsuário: {uname}", parse_mode="Markdown")


DESKTOP_UNIT = "gdm"


async def _desktop_state() -> str:
    r = await asyncio.to_thread(
        subprocess.run, ["systemctl", "is-active", DESKTOP_UNIT],
        capture_output=True, text=True, timeout=10,
    )
    return r.stdout.strip() or "desconhecido"


@master_only
async def cmd_desktop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Liga/desliga a interface gráfica (GDM). Sudo liberado só para start/stop gdm."""
    action = (ctx.args[0].lower() if ctx.args else "status")
    if action not in ("on", "off", "status"):
        await update.message.reply_text("Uso: /desktop `on|off|status`", parse_mode="Markdown")
        return
    if action != "status":
        verb = "start" if action == "on" else "stop"
        await update.message.chat.send_action(ChatAction.TYPING)
        try:
            r = await asyncio.to_thread(
                subprocess.run, ["sudo", "-n", "/usr/bin/systemctl", verb, DESKTOP_UNIT],
                capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            await update.message.reply_text("⚠️ O systemctl não respondeu em 60 s.")
            return
        if r.returncode != 0:
            err = (r.stderr or r.stdout).strip()[:500]
            await update.message.reply_text(f"⚠️ Falha ao executar `{verb}`:\n`{err}`", parse_mode="Markdown")
            return
    state = await _desktop_state()
    label = {"active": "🖥️ ligada", "inactive": "💤 desligada", "activating": "⏳ ligando",
             "deactivating": "⏳ desligando"}.get(state, state)
    await update.message.reply_text(f"Interface gráfica: {label}")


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
async def cmd_livros(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Liga, desliga ou consulta a biblioteca de livros."""
    action = ctx.args[0].lower() if ctx.args else "status"
    if action not in ("on", "off", "status"):
        await update.message.reply_text("Uso: /livros on|off|status")
        return
    if action == "status":
        estado = "🟢 ligada — http://livros.lab" if await _livros_running() else "🔴 desligada"
        revisao = "🟢 ligada" if await _revisao_ativa() else "🔴 desligada"
        duvidas = sum(len(q) for q in _revisao_pendencias().values())
        await update.message.reply_text(f"Biblioteca: {estado}\nRevisão automática: {revisao}\nDúvidas sem resposta: {duvidas}")
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    await send_chunks(update, await _livros_set(action == "on"))


@master_only
async def handle_livro(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Recebe um livro como documento, importa e oferece o envio ao Kindle."""
    doc = update.message.document
    nome = _livros_nome_seguro(doc.file_name)
    if not nome:
        await update.message.reply_text("📚 Só recebo livros: " + ", ".join(e[1:] for e in LIVROS_EXTS) + ".")
        return
    if (doc.file_size or 0) > LIVROS_MAX_BYTES:
        await update.message.reply_text("⚠️ O Telegram só me deixa baixar até 20 MB. Envie por http://livros.lab")
        return
    if not await _livros_running():
        await update.message.reply_text("🔴 A biblioteca está desligada. Use /livros on e mande de novo.")
        return
    await update.message.reply_text("📥 Importando...")
    fd, tmp = tempfile.mkstemp(prefix=".telegram-", dir=os.path.join(LIVROS_DIR, "data"))
    os.close(fd)
    try:
        await (await ctx.bot.get_file(doc.file_id)).download_to_drive(tmp)
        os.chmod(tmp, 0o644)
        info = await _livros_importar(tmp, nome)
    except LivrosError as e:
        await update.message.reply_text(str(e))
        return
    except Exception as e:
        logger.error("Falha ao importar livro [%s]: %s", type(e).__name__, e)
        await update.message.reply_text("⚠️ Falha ao importar o livro. Veja os logs do bot.")
        return
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    texto = f"📖 {info['titulo']}\n✍️ {info['autores']}"[:1000]
    revisando = await _revisao_ativa()
    if revisando:
        texto += "\n\n🔎 Vou revisar e aviso quando terminar."
    botoes = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Enviar sem esperar a revisão" if revisando else "📤 Enviar ao Kindle", callback_data=f"kindle:{info['id']}")],
    ])
    if info["capa"]:
        with open(info["capa"], "rb") as capa:
            await update.message.reply_photo(capa, caption=texto, reply_markup=botoes)
    else:
        await update.message.reply_text(texto, reply_markup=botoes)


@master_only
async def on_kindle_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer("Enviando...")
    await query.edit_message_reply_markup(None)   # evita envio duplicado por toque repetido
    book_id = int(query.data.split(":")[1])
    try:
        resultado = await _livros_enviar(book_id)
    except LivrosError as e:
        resultado = str(e)
    except httpx.HTTPError as e:
        logger.warning("Calibre-Web não respondeu: %s", type(e).__name__)
        resultado = "⚠️ A biblioteca não respondeu. Confira com /livros status."
    if not resultado.startswith("✅"):
        await query.edit_message_reply_markup(InlineKeyboardMarkup([
            [InlineKeyboardButton("🔁 Tentar de novo", callback_data=f"kindle:{book_id}")],
        ]))
    await update.effective_message.reply_text(resultado)


@master_only
async def on_revisao_button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Botões das mensagens de livros/auto.py: responder dúvida, desfazer e revisar de novo."""
    query = update.callback_query
    if not await _revisao_ativa():
        await query.answer("A revisão automática está desligada.", show_alert=True)
        return
    acao, livro, *resto = query.data.split(":")
    if acao == "resp":
        n, valor = resto
        if n not in _revisao_pendencias().get(livro, {}):
            await query.answer("Essa dúvida já foi resolvida.")
            await query.edit_message_reply_markup(None)
            return
        await asyncio.to_thread(_revisao_pedido, f"resposta-{livro}-{n}", valor)
        await query.answer("Anotado")
        await query.edit_message_text(f"{query.message.text}\n\n➡️ {'Aplicar' if valor == 's' else 'Deixar como está'}")
        return
    await asyncio.to_thread(_revisao_pedido, f"{acao}-{livro}")
    await query.answer("Certo, aviso quando terminar.")
    await query.edit_message_reply_markup(None)


async def _responde_duvida(update: Update) -> bool:
    """Texto escrito em resposta a uma dúvida da revisão. True se a mensagem era isso."""
    original = getattr(update.message, "reply_to_message", None)
    achada = _revisao_pergunta(original.message_id) if original else None
    if not achada:
        return False
    livro, n, q = achada
    texto = update.message.text.strip()
    simples = {"sim": "s", "s": "s", "não": "n", "nao": "n", "n": "n"}.get(texto.lower().rstrip(".!"))
    if q["tipo"] == "site" and not simples:
        await update.message.reply_text("Para essa, responda sim ou não.")
        return True
    await asyncio.to_thread(_revisao_pedido, f"resposta-{livro}-{n}", simples or texto[:200])
    await update.message.reply_text("📝 Anotado. Aplico e aviso em seguida.")
    return True


@master_only
async def cmd_links(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    local_ip, tailscale_ip = _address_snapshot()
    lines = ["*🖥️ Endereços dos serviços*\n"]
    for name, port, lab in SERVICES_LIST:
        lab_str = f"\n  `.lab`: `{lab}`" if lab else ""
        lines.append(
            f"*{name}*\n"
            f"  Local: `{local_ip}:{port}`\n"
            f"  VPN: `{tailscale_ip}:{port}`{lab_str}"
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
            running, total = await asyncio.to_thread(_project_status, pid)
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
        running, _ = await asyncio.to_thread(_project_status, pid)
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
    """Força rescan do Jellyfin e sincroniza listas no Radarr/Sonarr."""
    await update.message.chat.send_action(ChatAction.TYPING)
    results = []

    jf_key = JELLYFIN_API_KEY
    if not jf_key:
        results.append("*Jellyfin:* ⚠️ configure `JELLYFIN_API_KEY` em `.env`")
    else:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    "http://localhost:8096/Library/Refresh",
                    headers={"Authorization": f'MediaBrowser Token="{jf_key}"'},
                )
            results.append(
                "*Jellyfin:* ✅ scan iniciado" if resp.status_code in (200, 204)
                else f"*Jellyfin:* ❌ HTTP {resp.status_code}"
            )
        except Exception as e:
            results.append(f"*Jellyfin:* ❌ {e}")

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


def _fmt_uptime(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, _ = divmod(rem, 60)
    return f"{h}h {m}min" if h else f"{m}min"


@master_only
async def cmd_info(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"🤖 *{BOT_NAME}* — assistente privado\n\n"
        f"• Modelo: Codex `{CODEX_MODEL}` (somente leitura)\n"
        f"• Acesso: um administrador\n• Limite: {CODEX_TIMEOUT}s; intervalo: {CODEX_COOLDOWN_SECONDS}s\n"
        f"• No ar há: {_fmt_uptime(int(time.time() - _START_TS))}\n"
        f"• Whisper: `{WHISPER_SIZE}` ({WHISPER_DEVICE})\n• Workspace: `{WORKSPACE}`",
        parse_mode="Markdown",
    )


@master_only
async def cmd_selftest(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Roda a suíte de testes automáticos e reporta o resultado."""
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        r = await asyncio.to_thread(
            subprocess.run,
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
    if await _responde_duvida(update):
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    await route_and_reply(update, update.message.text or "")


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
        text = await transcribe(tmp_path)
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
    await route_and_reply(update, text)


# ─── Main ────────────────────────────────────────────────────────────────────

def load_whisper(size: str):
    """Tenta GPU (CUDA); cai para CPU se driver/libs indisponíveis.

    Em GPUs Pascal (ex.: GTX 1050 Ti, CC 6.1) float16/int8_float16 não têm
    compute eficiente; int8 (DP4A) é acelerado e cabe nos 4GB de VRAM.
    Tentamos do mais rápido/moderno ao mais compatível antes de cair pra CPU.
    """
    global WHISPER_DEVICE
    from faster_whisper import WhisperModel   # import pesado (~45 MB): só quando houver áudio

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
    admin_cmds = [
        BotCommand("status", "status dos containers"), BotCommand("ip", "IP local do servidor"),
        BotCommand("logs", "logs de um serviço"),
        BotCommand("restart", "reinicia um serviço"), BotCommand("banco", "controla PostgreSQL"),
        BotCommand("links", "endereços dos serviços"), BotCommand("projects", "controle dos projetos"),
        BotCommand("scan", "rescan e sync de mídia"), BotCommand("legendas", "busca no Bazarr"),
        BotCommand("rede", "mede qualidade de rede"), BotCommand("desktop", "interface gráfica on/off"),
        BotCommand("livros", "biblioteca on/off"), BotCommand("info", "detalhes do bot"),
        BotCommand("selftest", "suíte interna"), BotCommand("reboot", "reinicia o bot"),
        BotCommand("id", "mostra seu ID"), BotCommand("help", "comandos disponíveis"),
        BotCommand("ajuda", "exemplos"),
    ]
    try:
        await app.bot.delete_my_commands()   # sem menu para quem não é o administrador
        if MASTER_ID is not None:
            await app.bot.set_my_commands(admin_cmds, scope=BotCommandScopeChat(chat_id=MASTER_ID))
    except Exception as e:
        logger.warning("Falha ao registrar comandos: %s", e)
    logger.info("Bot pronto | Whisper %s sob demanda (descarrega após %d min)",
                WHISPER_SIZE, WHISPER_IDLE_S // 60)


async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE):
    """Falhas de rede do Telegram (502, timeout) são passageiras: uma linha de aviso basta."""
    err = ctx.error
    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning("Falha passageira na API do Telegram: %s", err)
        return
    logger.error("Erro não tratado no bot", exc_info=err)


def main():
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(on_startup).build()
    app.add_error_handler(on_error)
    app.add_handler(TypeHandler(Update, gate), group=-1)

    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("status",   cmd_status))
    app.add_handler(CommandHandler("ip",       cmd_ip))
    app.add_handler(CommandHandler("logs",     cmd_logs))
    app.add_handler(CommandHandler("restart",  cmd_restart))
    app.add_handler(CommandHandler("banco",    cmd_banco))
    app.add_handler(CommandHandler("links",    cmd_links))
    app.add_handler(CommandHandler("projects", cmd_projects))
    app.add_handler(CommandHandler("scan",     cmd_scan))
    app.add_handler(CommandHandler("legendas", cmd_legendas))
    app.add_handler(CommandHandler("info",    cmd_info))
    app.add_handler(CommandHandler("selftest", cmd_selftest))
    app.add_handler(CommandHandler("reboot",  cmd_reboot))
    app.add_handler(CommandHandler("rede",    cmd_rede))
    app.add_handler(CommandHandler("desktop", cmd_desktop))
    app.add_handler(CommandHandler("livros",  cmd_livros))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("ajuda",   cmd_ajuda))
    app.add_handler(CommandHandler("id",      cmd_id))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
    # block=False: importar/enviar leva minutos e não pode travar os outros comandos.
    app.add_handler(MessageHandler(filters.Document.ALL, handle_livro, block=False))
    app.add_handler(CallbackQueryHandler(on_kindle_button, pattern=r"^kindle:\d+$", block=False))
    app.add_handler(CallbackQueryHandler(on_revisao_button, pattern=r"^(?:resp:\d+:\d+:[sn]|(?:desfazer|revisar):\d+)$"))

    if MASTER_ID is None:
        logger.error("Sem TELEGRAM_USER_ID válido: o bot vai ignorar todas as mensagens")
    logger.info("Bot iniciado | Codex %s | acesso restrito ao administrador", CODEX_MODEL)
    # Só mensagens novas e botões: edições, grupos/canais e afins nem chegam ao bot.
    app.run_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY], drop_pending_updates=True)


if __name__ == "__main__":
    main()
