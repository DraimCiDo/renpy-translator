# -*- coding: utf-8 -*-
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import renpy_translator as rt

# так выглядят шаблоны, которые создаёт команда translate движка Ren'Py
TEMPLATE = r'''# TODO: Translation updated at 2026-12-20

# game/script.rpy:10
translate russian start_11111111:

    # e "He said \"hi\" to me.\nThen left."
    e "He said \"hi\" to me.\nThen left."

# game/script.rpy:11
translate russian start_22222222:

    # e @ happy "{color=#f00}Danger{/color} ahead, [name]!" with dissolve
    e @ happy "{color=#f00}Danger{/color} ahead, [name]!" with dissolve

# game/script.rpy:12
translate russian start_33333333:

    # voice "audio/a.ogg"
    # "Old Man" "こんにちは"
    voice "audio/a.ogg"
    "Old Man" "こんにちは"

# game/script.rpy:13
translate russian start_44444444:

    # e "Already done."
    e "Уже готово."

translate russian strings:

    # game/screens.rpy:5
    old "Start"
    new "Start"

    # game/screens.rpy:6
    old "Quit"
    new "Выйти"
'''


class Fake:
    tag = title = "fake"
    workers, max_lines, max_chars = 1, 5, 1000

    def __init__(self, change=lambda t: t):
        self.change = change

    def __call__(self, texts, attempt):
        return ["РУ " + self.change(t) for t in texts]


def project(translator, **kw):
    root = Path(tempfile.mkdtemp())
    tl = root / "game" / "tl" / "russian"
    tl.mkdir(parents=True)
    (root / "game" / "script.rpy").write_text("label start:\n", encoding="utf-8")
    (tl / "script.rpy").write_text(TEMPLATE, encoding="utf-8")
    result = rt.translate_project(root, "russian", translator, {}, {},
                                  root / "cache.json", log=lambda m: None, **kw)
    return root, result, (tl / "script.rpy").read_text(encoding="utf-8")


class Tests(unittest.TestCase):
    def test_fills_only_untranslated_lines(self):
        root, result, out = project(Fake())
        self.assertEqual(result, (4, 0))
        self.assertIn(r'    e "РУ He said \"hi\" to me.\nThen left."', out)
        self.assertIn('    e @ happy "РУ {color=#f00}Danger{/color} ahead, [name]!" with dissolve', out)
        self.assertIn('    "Old Man" "РУ こんにちは"', out)
        self.assertIn('    voice "audio/a.ogg"', out)
        self.assertIn('    e "Уже готово."', out)
        self.assertIn('old "Start"\n    new "РУ Start"', out)
        self.assertIn('new "Выйти"', out)
        self.assertIn('    # e @ happy "{color=#f00}', out)
        self.assertEqual((root / "game" / "script.rpy").read_text(encoding="utf-8"), "label start:\n")
        self.assertEqual(rt.find_untranslated(out.splitlines(True), "russian"), [])

    def test_lost_marker_falls_back_to_pieces(self):
        # модель выбрасывает метки: текст переводится по кускам, разметка остаётся из оригинала
        root, (done, failed), out = project(Fake(lambda t: t.replace("⟦0⟧", "")))
        self.assertEqual((done, failed), (4, 0))
        line = next(l for l in out.splitlines() if l.startswith("    e @ happy"))
        self.assertIn("{color=#f00}", line)
        self.assertIn("{/color}", line)
        self.assertIn("[name]", line)

    def test_missing_piece_does_not_stop_the_translator(self):
        parts, todo = rt.split_pieces("⟦0⟧Blood⟦1⟧. On his shirt")
        self.assertIsNone(rt.join_pieces(parts, todo, ["Кровь", None]))
        self.assertIsNone(rt.join_pieces(parts, todo, [" ⟦0⟧ ⟦1⟧ ", "На рубашке"]))
        self.assertIsNone(rt.unmask(None, {}, "Blood"))
        self.assertEqual(rt.join_pieces(parts, todo, ["Кровь", ". На рубашке"]),
                         "⟦0⟧Кровь⟦1⟧. На рубашке")

    def test_progress_excludes_markup_only_and_punctuation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "game/tl/russian/dialogue.rpy"
            script.parent.mkdir(parents=True)
            script.write_text(TEMPLATE + '\n    old "..."\n    new "..."\n'
                              '    old "[score]"\n    new "[score]"\n', encoding="utf-8")
            progress = mock.Mock()
            done = rt.translate_project(root, "russian", Fake(), {}, {}, root / "cache.json",
                                        progress=progress, log=lambda _: None)
            self.assertEqual(done, (4, 0))
            progress.assert_called_with(4, 4)

    def test_setup_keeps_fonts_that_have_the_letters(self):
        game = Path(tempfile.mkdtemp()) / "game"
        tl = game / "tl" / "russian"
        tl.mkdir(parents=True)
        (tl / rt.FONTS_NAME).write_text('{"keep": ["fonts/ok.ttf"]}', encoding="utf-8")
        rt.install_font(game, "russian", "", True)
        self.assertIn('_tr_keep = ["fonts/ok.ttf", "ok.ttf"]', (tl / rt.SETUP_NAME).read_text(encoding="utf-8"))

    def test_dead_translator_is_not_reported_as_success(self):
        def dead(texts, attempt):
            raise OSError("timeout")
        dead.tag = dead.title = "dead"
        dead.workers, dead.max_lines, dead.max_chars = 1, 5, 1000
        pause, rt.ERROR_PAUSE = rt.ERROR_PAUSE, 0
        try:
            with self.assertRaises(rt.Fatal):
                project(dead)
        finally:
            rt.ERROR_PAUSE = pause

    def test_markup_rules(self):
        src = "{b}[a[0]]{/b} 100%% %(n)s [[x]"
        masked, tokens = rt.mask(src, {})
        self.assertEqual(rt.unmask(masked, tokens, src), src)
        # переставленные теги и выдуманные скобки отвергаются
        self.assertIsNone(rt.unmask("⟦2⟧ x ⟦0⟧", ["{b}", "y", "{/b}"], "{b}y{/b}"))
        self.assertIsNone(rt.unmask("привет [name]", [], "hello"))

    def test_glossary(self):
        masked, tokens = rt.mask("Eileen [Eileen]", {"Eileen": "Эйлин"})
        self.assertEqual(rt.unmask(masked, tokens, "Eileen [Eileen]"), "Эйлин [Eileen]")
        self.assertEqual(rt.mask("Eileen [Eileen]", {"Alice": "Алиса", "Eileen": "Эйлин"}),
                         (masked, tokens))

    def test_glossary_only_lines_are_filled_locally(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "game/tl/russian/names.rpy"
            script.parent.mkdir(parents=True)
            script.write_text('translate russian strings:\n'
                              '    old "Eileen"\n    new ""\n'
                              '    old " {i}Eileen, [name]!{/i}{w} "\n    new ""\n'
                              '    old "[Eileen]"\n    new "[Eileen]"\n'
                              '    old "Alice"\n    new "Alice"\n'
                              '    old "Bob"\n    new "Bob"\n'
                              '    old "Ann"\n    new "Ann"\n', encoding="utf-8")
            model = mock.Mock(return_value="лишний запрос")
            glossary = {"Eileen": "Эйлин", "Alice": "{b}Алиса{/b}", "Bob": "[bob]", "Ann": "[Энн"}
            result = rt.translate_project(root, "russian", Fake(model), glossary, {},
                                          root / "cache.json", log=lambda m: None)
            self.assertEqual(result, (2, 3))
            model.assert_not_called()
            out = script.read_text(encoding="utf-8")
            self.assertIn('new "Эйлин"', out)
            self.assertIn('new " {i}Эйлин, [name]!{/i}{w} "', out)
            self.assertIn('new "[Eileen]"', out)
            self.assertIn('new "Alice"', out)
            self.assertIn('new "Bob"', out)
            self.assertIn('new "Ann"', out)

    def test_escaping_round_trip(self):
        raw = r'a \"b\" \n c \\ d \  e'
        self.assertEqual(rt.unescape(rt.escape(rt.unescape(raw))), rt.unescape(raw))

    def test_long_lines_get_smaller_font(self):
        self.assertEqual(rt.fit_to_box("коротко", 33, 200), "коротко")
        self.assertTrue(rt.fit_to_box("д" * 400, 33, 200).startswith("{size=-"))

    def test_font_setup_and_coverage(self):
        game = Path(tempfile.mkdtemp())
        rt.install_font(game, "russian", "", True)
        setup = (game / "tl" / "russian" / rt.SETUP_NAME).read_text(encoding="utf-8")
        self.assertIn('define config.language = "russian"', setup)
        self.assertIn('_tr_font = "DejaVuSans.ttf"', setup)
        arial = Path("C:/Windows/Fonts/arial.ttf")
        if arial.exists():
            self.assertEqual(rt.font_missing_chars(arial, rt.LANGUAGES["Русский"][2]), "")
            self.assertNotEqual(rt.font_missing_chars(arial, "あ中"), "")

    def test_engine_memory_error_only_while_loading(self):
        for output, error in (
            (b"MemoryError\r\n\r\nWhile loading the script.", rt.EngineMemoryError),
            (b'File "renpy/script.py", line 453, in load_script\nMemoryError', rt.EngineMemoryError),
            (b"MemoryError\nWhile executing init code:", rt.Fatal),
            (b"SyntaxError\nWhile loading the script.", rt.Fatal),
        ):
            result = rt.subprocess.CompletedProcess([], 1, b"Full traceback:\n", output)
            with self.subTest(output=output), mock.patch.object(rt.subprocess, "run", return_value=result):
                with self.assertRaises(rt.Fatal) as caught:
                    rt.run_engine(Path("."), ["python"])
                self.assertIs(type(caught.exception), error)

    def _template_calls(self, *replies, error=None):
        """Имитируем движок. Возвращаем команды и наличие экономного режима."""
        import re
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            game = root / "game"
            metrics = game / "tl" / "russian" / rt.METRICS_NAME
            metrics.parent.mkdir(parents=True)
            metrics.write_bytes(b'{"size":12}')
            original = game / (rt.DUMP_NAME + ".rpy")
            original.write_bytes(b"# original")
            calls = []

            def engine(root, cmd):
                scripts = [p for p in game.glob("*.rpy") if p != original]
                for script in scripts:
                    script.with_suffix(".rpyc").touch()
                    script.with_suffix(".rpyo").touch()
                sources = [p.read_text(encoding="utf-8") for p in scripts]
                reply = replies[len(calls)]
                calls.append((cmd[-2], rt.LOW_MEMORY_SCRIPT in sources))
                self.assertEqual(metrics.read_bytes(), b'{"size":12}')
                if cmd[-2] == "translator_dump" and reply and not isinstance(reply, rt.EngineMemoryError):
                    # Ищем имя файла прямо в переданном движку скрипте.
                    name = re.search(r'translator_metrics_\w+\.tmp', "".join(sources)).group()
                    # При сбое в самой команде мог остаться недописанный файл.
                    (metrics.parent / name).write_bytes(b"{" if isinstance(reply, Exception) else reply)
                if isinstance(reply, Exception):
                    raise reply

            cmd = ["python", "Game.py", str(root), "translate", "russian"]
            with mock.patch.object(rt, "engine_command", return_value=cmd), \
                    mock.patch.object(rt, "run_engine", engine):
                if error:
                    with self.assertRaises(error):
                        rt.generate_templates(root, "russian", "", lambda m: None)
                else:
                    rt.generate_templates(root, "russian", "", lambda m: None)
            self.assertEqual(metrics.read_bytes(), b'{"size":12}' if error else replies[-1])
            self.assertEqual(original.read_bytes(), b"# original")
            self.assertEqual({p for p in game.rglob("*") if p.is_file()}, {original, metrics})
            return calls

    def test_templates_retry_only_failed_step(self):
        new = b'{"size":24}'
        translate, dump = ("translate", False), ("translator_dump", False)
        self.assertEqual(self._template_calls(None, new), [translate, dump])
        self.assertEqual(self._template_calls(rt.EngineMemoryError(), None, new),
                         [translate, ("translate", True), ("translator_dump", True)])
        self.assertEqual(self._template_calls(None, rt.EngineMemoryError(), new),
                         [translate, dump, ("translator_dump", True)])

    def test_templates_keep_metrics_on_failure_and_limit_retries(self):
        oom = rt.EngineMemoryError
        translate, dump = ("translate", False), ("translator_dump", False)
        self.assertEqual(self._template_calls(oom(), oom(), error=oom),
                         [translate, ("translate", True)])
        self.assertEqual(self._template_calls(oom(), None, oom(), error=oom),
                         [translate, ("translate", True), ("translator_dump", True)])
        self.assertEqual(self._template_calls(None, rt.Fatal(), error=rt.Fatal), [translate, dump])
        # Успешный код возврата без свежих замеров не считается успехом.
        self.assertEqual(self._template_calls(None, None, error=rt.Fatal), [translate, dump])

    def test_engine_command(self):
        root = Path(tempfile.mkdtemp())
        (root / "lib" / "py3-windows-x86_64").mkdir(parents=True)
        (root / "lib" / "py3-windows-x86_64" / "python.exe").touch()
        (root / "Game.py").touch()
        cmd = rt.engine_command(root, "russian")
        self.assertEqual(cmd[1:], [str(root / "Game.py"), str(root), "translate", "russian"])


    def test_every_service_can_be_built(self):
        for name, info in rt.SERVICES.items():
            tr = rt.make_translator(name, ["k"], "Русский", "ru", "m")
            self.assertEqual(tr.tag, "%s|%s" % (name, "m" if info["model"] else ""))
            if info["key"]:
                with self.assertRaises(rt.Fatal):
                    rt.make_translator(name, [], "Русский", "ru", "m")

    def test_ollama_uses_native_chat_without_thinking(self):
        logs = []
        tr = rt.make_translator("ollama", [], "Русский", "ru", "qwen", log=logs.append)
        data = {"message": {"content": "0: Привет, ⟦0⟧!\n1: До встречи.",
                            "thinking": "0: Служебный текст"}}
        with mock.patch.object(rt, "http_json", return_value=data) as http:
            result = tr(["Hello, ⟦0⟧!", "See you."], 0, ["{b}Эйлин{/b}, женщина", ""])
            self.assertEqual(result, ["Привет, ⟦0⟧!", "До встречи."])
            url, body = http.call_args.args
            self.assertEqual(url, rt.OLLAMA_URL + "/api/chat")
            self.assertIs(body["think"], False)
            self.assertIs(body["stream"], False)
            self.assertEqual(body["model"], "qwen")
            self.assertEqual(body["options"]["temperature"], 0.2)
            self.assertIn("0 (Эйлин, женщина): Hello, ⟦0⟧!", body["messages"][0]["content"])
            self.assertIn("1: See you.", body["messages"][0]["content"])
            self.assertNotIn("reasoning_effort", body)
            tr.ask("Вопрос", 100)
            self.assertEqual(http.call_args.args[1]["options"]["num_predict"], 100)
            self.assertIs(http.call_args.args[1]["think"], False)
        self.assertEqual(len(logs), 1)
        self.assertNotIn("Служебный текст", logs[0])

    def test_ollama_does_not_retry_with_defaults(self):
        error = urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b"unsupported think value"))
        with mock.patch.object(rt, "http_json", side_effect=error) as http:
            tr = rt.make_translator("ollama", [], "Русский", "ru", "model")
            with self.assertRaisesRegex(rt.Fatal, "think=false"):
                tr(["Test"], 0)
            self.assertEqual(http.call_count, 1)

    def test_ollama_rejects_truncation_reasoning_and_shifted_numbers(self):
        tr = rt.make_translator("ollama", [], "Русский", "ru", "m", log=lambda _: None)
        data = {"done_reason": "length", "message": {"content": "0: Обрезано"}}
        with mock.patch.object(rt, "http_json", return_value=data):
            with self.assertRaises(rt.TooBig):
                tr(["First", "Second"], 0)
            self.assertEqual(tr(["First"], 0), [None])
            data["done_reason"] = "stop"
            data["message"]["content"] = "<think>\n0: Мусор\n</think>\n0: Хорошо."
            self.assertEqual(tr(["First"], 0), ["Хорошо."])
            data["message"]["content"] = "1: Первый\n2: Второй"
            self.assertEqual(tr(["First", "Second"], 0), [None, None])
            self.assertEqual(tr(["First", "Second", "Third"], 0), [None] * 3)
            data["message"]["content"] = "Без номера"
            self.assertEqual(tr(["First"], 0), [None])
        self.assertEqual(rt.parse_reply("0: Лишний", 1), [None])

    def test_resume_uses_only_existing_templates_and_prepared_ollama_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            script = root / "game/tl/russian/dialogue.rpy"
            script.parent.mkdir(parents=True)
            (script.parent / "common.rpy").write_text(TEMPLATE, encoding="utf-8")
            script.write_text('init python:\n    pass\n', encoding="utf-8")
            s = dict(language="Русский", folder=folder, font="", service="ollama", boost=False,
                     timeout=60, glossary="", sdk="", autolang=True, hero="м", shrink=False,
                     people="e = ж, Эйлин", reuse_templates=True, redo=False)

            def run():
                return rt.run_job(s, {}, {"ollama": "qwen"}, None, lambda m: None,
                                  lambda a, b: None, lambda: False)

            data = {"message": {"content": "0: Привет, ⟦0⟧!"}}
            with mock.patch.object(rt, "generate_templates") as engine, \
                    mock.patch.object(rt, "data_dir", return_value=root), \
                    mock.patch.object(rt, "guess_genders", return_value={}) as guess, \
                    mock.patch.object(rt, "http_json", return_value=data) as http:
                with self.assertRaisesRegex(rt.Fatal, "нет шаблонов"):
                    run()
                (script.parent / "common.rpy").unlink()
                src = 'e " {i}Hello, [player]!{/i}{w} "'
                script.write_text('translate russian a_1:\n    # %s\n    %s\n' % (src, src),
                                  encoding="utf-8")
                run()
                guess.assert_not_called()
                self.assertEqual(http.call_count, 1)
                prompt = http.call_args.args[1]["messages"][0]["content"]
                self.assertIn("0 (Эйлин, женщина): Hello, ⟦0⟧!", prompt)
                for code in ("[player]", "{i}", "{w}", "translate russian"):
                    self.assertNotIn(code, prompt)
                self.assertIn('e " {i}Привет, [player]!{/i}{w} "', script.read_text(encoding="utf-8"))
                s["ollama_guess"] = True
                run()
                guess.assert_called_once()
                engine.assert_not_called()
                self.assertEqual(http.call_count, 1)

    def test_limits_and_bad_keys(self):
        def http_error(code, headers=None):
            return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(b""))
        replies = [http_error(401), http_error(429, {"Retry-After": "0"}),
                   {"choices": [{"message": {"content": "ID0: a\nID1: b"}}]}]
        def fake(*a, **k):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        real, rt.http_json = rt.http_json, fake
        try:
            tr = rt.make_translator("groq", ["bad", "good"], "Русский", "ru", "m",
                                    log=lambda m: None)
            self.assertEqual(tr(["x", "y"], 0), ["a", "b"])
            self.assertEqual([k["dead"] for k in tr.keys], [True, False])
            replies.append(http_error(429, {"Retry-After": "86400"}))
            with self.assertRaises(rt.Fatal):
                tr(["x"], 0)
        finally:
            rt.http_json = real


    def test_limited_service_hands_work_to_another(self):
        class Limited(Fake):
            title = "limited"

            def __call__(self, texts, attempt):
                raise rt.Busy(30)

        class Small(Fake):
            title = "small"

            def __call__(self, texts, attempt):
                if len(texts) > 1:
                    raise rt.TooBig()
                return super().__call__(texts, attempt)

        start = rt.time.time()
        root, result, out = project([Limited(), Small()])
        self.assertEqual(result, (4, 0))
        self.assertLess(rt.time.time() - start, 5)

    def test_google_splits_glued_lines_instead_of_one_by_one(self):
        calls = []
        tr = rt.make_translator("google", [], "Русский", "ru")

        def one(text):
            calls.append(text)
            lines = text.split("\n")
            return " ".join(lines) if len(lines) > 4 else text

        tr.one = one
        self.assertEqual(tr([str(i) for i in range(8)], 0), [str(i) for i in range(8)])
        self.assertEqual(len(calls), 3)


    def test_blocked_address_is_reported_at_once(self):
        def blocked(*a, **k):
            body = io.BytesIO(b"Our systems have detected unusual traffic")
            raise urllib.error.HTTPError("u", 429, "x", {}, body)
        real, rt.http_json = rt.http_json, blocked
        try:
            tr = rt.make_translator("google", [], "Русский", "ru")
            with self.assertRaisesRegex(rt.Fatal, "заблокировал"):
                tr(["a"], 0)
        finally:
            rt.http_json = real


    def test_first_and_latest_backups_are_kept(self):
        root = Path(tempfile.mkdtemp())
        tl = root / "tl"
        tl.mkdir()
        (tl / "script.rpy").write_text("new", encoding="utf-8")
        for name in ("tl_backup_1", "tl_backup_russian_2", "tl_backup_german_3",
                     "tl_backup_russian_4_redo",
                     "tl_backup_mine", "backup_4_567"):
            (root / name).mkdir()
        new = rt.make_backup(root, tl, "russian", lambda m: None)
        self.assertEqual(sorted(p.name for p in root.iterdir()),
                         sorted(["tl", new.name, "tl_backup_1", "tl_backup_german_3",
                                 "tl_backup_russian_4_redo", "tl_backup_mine", "backup_4_567"]))
        # ничего не изменилось - новая копия не нужна
        self.assertEqual(rt.make_backup(root, tl, "russian", lambda m: None), new)

    def test_failed_backup_stops_before_changes(self):
        root = Path(tempfile.mkdtemp())
        (root / "tl").mkdir()
        (root / "tl" / "a.rpy").write_text("x", encoding="utf-8")
        with mock.patch.object(rt.shutil, "copytree", side_effect=OSError("диск полон")):
            with self.assertRaises(rt.Fatal):
                rt.make_backup(root, root / "tl", "russian", lambda m: None)
        self.assertEqual([p.name for p in root.iterdir()], ["tl"])

    def test_author_translation_survives_redo_and_later_runs(self):
        root = Path(tempfile.mkdtemp())
        script = root / "game" / "tl" / "russian" / "script.rpy"
        script.parent.mkdir(parents=True)
        original = TEMPLATE + '\ntranslate russian dots_1:\n\n    # e "..."\n    e "..."\n'
        script.write_text(original, encoding="utf-8")

        def engine(*args):              # движок дописывает файлы в tl
            with open(script, "a", encoding="utf-8") as f:
                f.write("# engine\n")

        s = dict(language="Русский", folder=str(root), font="", service="google", boost=False,
                 timeout=10, glossary="", sdk="", autolang=True, people="", shrink=True)
        with mock.patch.object(rt, "generate_templates", engine), \
                mock.patch.object(rt, "build_pool", lambda *a, **k: [Fake()]), \
                mock.patch.object(rt, "data_dir", lambda: root):
            for redo in (False, True, False, False):
                rt.run_job(dict(s, redo=redo), {}, {}, {}, lambda m: None,
                           lambda a, b: None, lambda: False)
        self.assertNotIn("Уже готово", script.read_text(encoding="utf-8"))
        copies = [(p / "script.rpy").read_text(encoding="utf-8")
                  for p in root.glob("tl_backup_*")]
        self.assertIn(original, copies)

    def test_reply_without_marker_is_not_a_translation(self):
        self.assertEqual(rt.parse_reply("I'm sorry, I can't help with that.", 1), [None])
        self.assertEqual(rt.parse_reply("ID0 (Мама (злая), женщина): Привет", 1), ["Привет"])
        self.assertEqual(rt.parse_reply("ID0: (шёпотом): Привет", 1), ["(шёпотом): Привет"])

    def test_duplicate_reply_ids_require_retry_only_for_ambiguous_lines(self):
        reply = "ID1: Да\nID0: Раз\nID0 (Мама): Два\nID0: Три\nID2: Нет"
        self.assertEqual(rt.parse_reply(reply, 3), [None, "Да", "Нет"])

    def test_edge_spaces_are_kept(self):
        self.assertEqual(rt.peel(" what? {w}"), (" ", "what?", " {w}"))
        self.assertEqual(rt.peel("  "), ("  ", "", ""))
        root = Path(tempfile.mkdtemp())
        path = root / "game" / "tl" / "russian" / "a.rpy"
        path.parent.mkdir(parents=True)
        path.write_text('translate russian a_1:\n\n    # extend " what?"\n    extend " what?"\n',
                        encoding="utf-8")
        rt.translate_project(root, "russian", Fake(), {}, {}, root / "c.json", log=lambda m: None)
        self.assertIn('    extend " РУ what?"', path.read_text(encoding="utf-8"))

    def test_too_big_single_line_fails_instead_of_looping(self):
        calls = []

        class Big(Fake):
            def __call__(self, texts, attempt):
                calls.append(texts)
                raise rt.TooBig()

        start = rt.time.time()
        _, result, _ = project(Big(), cancelled=lambda: rt.time.time() - start > 10)
        self.assertEqual(result, (0, 4))
        self.assertLess(len(calls), 25)


    def test_speaker_and_gender_reach_the_model(self):
        class Model(Fake):
            context = True
            seen = []

            def __call__(self, texts, attempt, who=None):
                self.seen.extend(who)
                return super().__call__(texts, attempt)

        root, result, out = project(Model(), names={"e": "Eileen"},
                                    people=rt.parse_characters("Eileen = ж, Эйлин"))
        self.assertIn("Эйлин, женщина", Model.seen)
        self.assertIn("Old Man", Model.seen)
        self.assertIn("(Эйлин, женщина): x", rt.prompt_for(["x"], "Русский", ["Эйлин, женщина"]))
        self.assertEqual(rt.parse_reply("ID0 (Эйлин): да", 1), ["да"])

    def test_redo_replaces_an_earlier_translation(self):
        root, _, _ = project(Fake())
        result = rt.translate_project(root, "russian", Fake(lambda t: "2 " + t), {}, {},
                                      root / "cache.json", log=lambda m: None, redo=True)
        out = (root / "game/tl/russian/script.rpy").read_text(encoding="utf-8")
        self.assertEqual(result, (6, 0))
        self.assertIn('e "РУ 2 Already done."', out)
        self.assertNotIn("РУ РУ", out)

    def test_genders_are_guessed_only_for_new_characters(self):
        class Model:
            def ask(self, prompt, max_tokens):
                return "Sayori = ж\nрассказчик = м\nчужой = м"

        got = rt.guess_genders(Model(), {"s": "Sayori", "m": "Monika"},
                               {"s": ["a"], "m": ["b"], rt.NARRATOR: ["c"]},
                               {"Monika": ("ж", "")})
        self.assertEqual(got, {"Sayori": "ж", rt.NARRATOR: "м"})


    def test_wrapping_tags_are_not_sent_to_the_model(self):
        self.assertEqual(rt.peel("{i}(Hm?){/i}{w}"), ("{i}", "(Hm?)", "{/i}{w}"))
        self.assertEqual(rt.peel(" {w} {i} {b} Hi! {/b} {/i}{w} "),
                         (" {w} {i} {b} ", "Hi!", " {/b} {/i}{w} "))
        self.assertEqual(rt.peel(" Hi {{w} "), (" ", "Hi {{w}", " "))
        self.assertEqual(rt.peel("{i}a{/i} b {i}c{/i}"), ("", "{i}a{/i} b {i}c{/i}", ""))
        self.assertEqual(rt.peel("plain [x]"), ("", "plain [x]", ""))


    def test_more_keys_mean_more_parallel_requests(self):
        def workers(n):
            return rt.make_translator("groq", ["k"] * n, "Русский", "ru", "m").workers
        self.assertEqual((workers(1), workers(2), workers(9)), (2, 4, 6))


    def test_speech_and_image_models_are_never_chosen(self):
        for bad in ("gemini-2.5-flash-preview-tts", "gemini-3-pro-image", "whisper-large-v3",
                    "gemini-live-2.5", "llama-guard-4"):
            self.assertFalse(rt.suitable(bad), bad)
        for good in ("gemini-3.5-flash-lite", "llama-3.3-70b-versatile",
                     "mistral-small-latest", "nvidia/nemotron:free"):
            self.assertTrue(rt.suitable(good), good)
        names = ["gemini-3.5-flash-preview-tts", "gemini-3.5-flash-lite", "gemini-3.8-pro"]
        self.assertEqual(rt.preferred("gemini", names), "gemini-3.5-flash-lite")


    def test_shrinking_never_closes_over_game_tags(self):
        line = "{if=x}" + "д" * 400
        self.assertEqual(rt.fit_to_box(line, 33, 200)[-10:], line[-10:])
        self.assertNotIn("{/size}", rt.fit_to_box(line, 33, 200))
        self.assertTrue(rt.fit_to_box("{i}" + "д" * 400 + "{/i}{w}", 33, 200).endswith("{/size}"))

    def test_game_tags_cannot_be_reordered(self):
        src = "{if=a}one{/if}{else}two{/else}"
        masked, tokens = rt.mask(src, {})
        self.assertEqual(rt.unmask(masked, tokens, src), src)
        self.assertIsNone(rt.unmask("⟦2⟧раз⟦1⟧⟦0⟧два⟦3⟧", tokens, src))


    def test_lone_percent_is_doubled_only_where_the_engine_formats(self):
        self.assertEqual(rt.escape_percent("скидка 50%.", "50 percent off."), "скидка 50%%.")
        self.assertEqual(rt.escape_percent("100%% и %(name)s", "100%% and %(name)s"),
                         "100%% и %(name)s")
        self.assertEqual(rt.escape_percent("Громкость 100%", "Volume 100%"), "Громкость 100%")
        self.assertEqual(rt.escape_percent("Слот %s: 100%", "Slot %s: full"), "Слот %s: 100%%")
        # то, что получилось, старое форматирование должно переварить
        self.assertEqual(rt.escape_percent("на 100% точно", "for sure") % {}, "на 100% точно")


if __name__ == "__main__":
    unittest.main()
