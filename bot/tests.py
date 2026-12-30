#!/usr/bin/env python3
"""Testes do bot: acesso exclusivo do administrador, /desktop e Whisper sob demanda."""
import os
import sys
import unittest

os.environ.setdefault("TELEGRAM_TOKEN", "test:fake_token")
os.environ.setdefault("TELEGRAM_USER_ID", "99999")
os.environ.setdefault("WORKSPACE", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot  # noqa: E402


class TestSingleAdminAuthorization(unittest.TestCase):
    def test_accepts_one_positive_id(self):
        self.assertEqual(bot._parse_user_id(" 12345 "), 12345)

    def test_rejects_multiple_ids(self):
        self.assertIsNone(bot._parse_user_id("12345,67890"))
        self.assertIsNone(bot._parse_user_id("12345;67890"))

    def test_rejects_invalid_or_nonpositive_ids(self):
        for value in ("", "abc", "0", "-123"):
            with self.subTest(value=value):
                self.assertIsNone(bot._parse_user_id(value))


def _update(uid, chat_id=None, chat_type="private", has_message=True):
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock
    msg = NS(reply_text=AsyncMock(), chat=NS(send_action=AsyncMock())) if has_message else None
    return NS(
        effective_user=NS(id=uid, username="x") if uid is not None else None,
        effective_chat=NS(id=uid if chat_id is None else chat_id, type=chat_type),
        effective_message=msg, message=msg,
    )


class TestOnlyMasterCanTalk(unittest.IsolatedAsyncioTestCase):
    MASTER = 99999

    def test_master_private_chat_is_allowed(self):
        self.assertTrue(bot.is_master_chat(_update(self.MASTER)))

    def test_rejects_strangers_groups_and_non_messages(self):
        cases = {
            "estranho": _update(12345),
            "master em grupo": _update(self.MASTER, chat_id=-100123, chat_type="supergroup"),
            "master em canal": _update(self.MASTER, chat_id=-100555, chat_type="channel"),
            "sem usuário": _update(None),
            "sem mensagem": _update(self.MASTER, has_message=False),
        }
        for name, upd in cases.items():
            with self.subTest(name):
                self.assertFalse(bot.is_master_chat(upd))

    async def test_gate_stops_strangers_silently(self):
        upd = _update(12345)
        with self.assertRaises(bot.ApplicationHandlerStop):
            await bot.gate(upd, None)
        upd.message.reply_text.assert_not_awaited()

    async def test_gate_lets_master_through(self):
        self.assertIsNone(await bot.gate(_update(self.MASTER), None))

    async def test_commands_ignore_strangers_without_reply(self):
        from types import SimpleNamespace as NS
        for cmd in (bot.cmd_id, bot.cmd_help, bot.cmd_start, bot.cmd_desktop,
                    bot.cmd_livros, bot.handle_livro, bot.on_kindle_button, bot.on_revisao_button):
            upd = _update(12345)
            with self.subTest(cmd.__name__ if hasattr(cmd, "__name__") else cmd):
                await cmd(upd, NS(args=["on"]))
                upd.message.reply_text.assert_not_awaited()


class TestDesktopCommand(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from unittest.mock import patch
        self.calls = []

        def fake_run(cmd, **kw):
            from types import SimpleNamespace as NS
            self.calls.append(cmd)
            if cmd[:2] == ["systemctl", "is-active"]:
                return NS(returncode=0, stdout="active\n", stderr="")
            return NS(returncode=0, stdout="", stderr="")

        self.patcher = patch.object(bot.subprocess, "run", side_effect=fake_run)
        self.patcher.start()

    async def asyncTearDown(self):
        self.patcher.stop()

    async def test_on_uses_only_the_allowed_sudo_command(self):
        from types import SimpleNamespace as NS
        upd = _update(99999)
        await bot.cmd_desktop(upd, NS(args=["on"]))
        self.assertIn(["sudo", "-n", "/usr/bin/systemctl", "start", "gdm"], self.calls)
        self.assertIn("ligada", upd.message.reply_text.await_args.args[0])

    async def test_off_and_invalid_action(self):
        from types import SimpleNamespace as NS
        await bot.cmd_desktop(_update(99999), NS(args=["off"]))
        self.assertIn(["sudo", "-n", "/usr/bin/systemctl", "stop", "gdm"], self.calls)
        self.calls.clear()
        upd = _update(99999)
        await bot.cmd_desktop(upd, NS(args=["rm -rf /"]))
        self.assertEqual(self.calls, [])
        self.assertIn("Uso", upd.message.reply_text.await_args.args[0])


class TestLivros(unittest.IsolatedAsyncioTestCase):
    def test_safe_filename(self):
        self.assertEqual(bot._livros_nome_seguro("../../etc/Dom Casmurro.EPUB"), "Dom Casmurro.epub")
        self.assertEqual(bot._livros_nome_seguro("..\\a\nb.epub"), "a_b.epub")
        for nome in (None, "", ".epub", "x.sh", "livro.epub.exe", "semextensao"):
            with self.subTest(nome=nome):
                self.assertIsNone(bot._livros_nome_seguro(nome))

    async def test_on_off_commands(self):
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        calls = []

        def fake_run(cmd, **kw):
            calls.append((cmd, kw.get("cwd")))
            return NS(returncode=0, stdout="", stderr="")

        with patch.object(bot.subprocess, "run", side_effect=fake_run):
            await bot.cmd_livros(_update(99999), NS(args=["on"]))
            await bot.cmd_livros(_update(99999), NS(args=["off"]))
            await bot.cmd_livros(_update(99999), NS(args=["apagar"]))
        self.assertEqual(calls, [(["docker", "compose", "up", "-d"], bot.LIVROS_DIR),
                                 (["docker", "compose", "stop"], bot.LIVROS_DIR)])

    async def test_rejects_wrong_type_large_file_and_library_off(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock, patch
        casos = [("a.zip", 10, True, "Só recebo"), ("a.epub", 21 * 1024 * 1024, True, "20 MB"),
                 ("a.epub", 10, False, "desligada")]
        for nome, tamanho, ligada, esperado in casos:
            with self.subTest(esperado), patch.object(bot, "_livros_running", AsyncMock(return_value=ligada)):
                upd = _update(99999)
                upd.message.document = NS(file_name=nome, file_size=tamanho, file_id="x")
                ctx = NS(bot=NS(get_file=AsyncMock()))
                await bot.handle_livro(upd, ctx)
                self.assertIn(esperado, upd.message.reply_text.await_args.args[0])
                ctx.bot.get_file.assert_not_awaited()

    async def test_failed_send_offers_retry(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock, patch
        upd = _update(99999)
        upd.callback_query = NS(data="kindle:7", answer=AsyncMock(), edit_message_reply_markup=AsyncMock())
        with patch.object(bot, "_livros_enviar", AsyncMock(side_effect=bot.LivrosError("❌ falhou"))):
            await bot.on_kindle_button(upd, None)
        botao = upd.callback_query.edit_message_reply_markup.await_args.args[0].inline_keyboard[0][0]
        self.assertEqual(botao.callback_data, "kindle:7")
        self.assertEqual(upd.message.reply_text.await_args.args[0], "❌ falhou")


class TestRevisaoLivros(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import json, os, tempfile
        from unittest.mock import AsyncMock, patch
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        os.mkdir(self.dir.name + "/pedidos")
        with open(self.dir.name + "/pendencias.json", "w") as f:
            json.dump({"50": {"0": {"tipo": "troca", "msg": 700}, "1": {"tipo": "site", "msg": 701}}}, f)
        for p in (patch.object(bot, "LIVROS_REVISAO", self.dir.name),
                  patch.object(bot, "_revisao_ativa", AsyncMock(return_value=True))):
            p.start(); self.addCleanup(p.stop)

    def pedidos(self):
        import os
        d = self.dir.name + "/pedidos/"
        return {n: open(d + n).read() for n in os.listdir(d)}

    async def test_buttons_become_requests(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        for dado in ("resp:50:0:s", "resp:50:9:s", "desfazer:50"):
            upd = _update(99999)
            upd.callback_query = NS(data=dado, answer=AsyncMock(), edit_message_reply_markup=AsyncMock(),
                                    edit_message_text=AsyncMock(), message=NS(text="?"))
            await bot.on_revisao_button(upd, None)
        self.assertEqual(self.pedidos(), {"resposta-50-0": "s", "desfazer-50": ""})

    async def test_written_reply_answers_question(self):
        from types import SimpleNamespace as NS
        for msg, texto, esperado in ((700, "não sou", True), (701, "talvez", True), (701, "Não", True), (999, "oi", False)):
            upd = _update(99999); upd.message.text = texto; upd.message.reply_to_message = NS(message_id=msg)
            self.assertEqual(await bot._responde_duvida(upd), esperado)
        self.assertEqual(self.pedidos(), {"resposta-50-0": "não sou", "resposta-50-1": "n"})


class _FakeSegment:
    def __init__(self, text):
        self.text = text


class _FakeModel:
    def transcribe(self, path, language):
        return [_FakeSegment(" olá"), _FakeSegment("mundo ")], None


class TestWhisperOnDemand(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.loads = 0
        self._orig = (bot.load_whisper, bot.WHISPER_IDLE_S)

        def fake_load(size):
            self.loads += 1
            bot.WHISPER_DEVICE = "CPU int8"
            return _FakeModel()

        bot.load_whisper = fake_load
        bot.WHISPER_IDLE_S = 0.2
        bot.WHISPER_MODEL = None
        bot._whisper_lock = bot.asyncio.Lock()
        bot._whisper_unload_task = None

    async def asyncTearDown(self):
        if bot._whisper_unload_task:
            bot._whisper_unload_task.cancel()
        bot.load_whisper, bot.WHISPER_IDLE_S = self._orig
        bot.WHISPER_MODEL = None

    async def test_not_loaded_until_first_audio(self):
        self.assertIsNone(bot.WHISPER_MODEL)
        self.assertEqual(self.loads, 0)

    async def test_loads_once_reuses_and_unloads_when_idle(self):
        self.assertEqual(await bot.transcribe("a.ogg"), "olá mundo")
        self.assertEqual(await bot.transcribe("b.ogg"), "olá mundo")
        self.assertEqual(self.loads, 1)
        self.assertIsNotNone(bot.WHISPER_MODEL)
        await bot.asyncio.sleep(0.4)
        self.assertIsNone(bot.WHISPER_MODEL)
        self.assertEqual(bot.WHISPER_DEVICE, "não carregado")
        await bot.transcribe("c.ogg")
        self.assertEqual(self.loads, 2)

    async def test_use_postpones_unload(self):
        await bot.transcribe("a.ogg")
        await bot.asyncio.sleep(0.12)
        await bot.transcribe("b.ogg")
        await bot.asyncio.sleep(0.12)
        self.assertIsNotNone(bot.WHISPER_MODEL)


if __name__ == "__main__":
    unittest.main()
