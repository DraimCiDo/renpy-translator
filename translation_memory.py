# -*- coding: utf-8 -*-
"""Локальная память переводов. Запросов к модели здесь нет."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path


# У старых кэшей нет надёжных сведений о сцене. Разрешаем только
# самостоятельные строки, а не произвольные вхождения слов в предложении.
MENU = {
    "Start", "New Game", "Continue", "Back", "Return", "Next", "Previous",
    "Save", "Load", "Save Game", "Load Game", "Quick Save", "Quick Load",
    "Preferences", "Settings", "Options", "Main Menu", "History", "Skip",
    "Help", "About", "Quit", "Exit", "Delete", "Cancel", "Confirm",
    "Yes", "No", "OK", "Close", "Language", "Fullscreen", "Windowed",
    "Music Volume", "Sound Volume", "Voice Volume", "Text Speed", "Auto-Forward Time",
}
LABELS = {"Main Menu", "New Game", "Load Game", "Save Game", "Quick Save",
          "Quick Load", "Settings", "Preferences", "Music Volume", "Sound Volume",
          "Voice Volume", "Text Speed", "Auto-Forward Time"}
# Короткие ответы без рода и обращения. Регистр и пунктуация в ключе точные.
PHRASES = {
    "thank you", "thanks", "thank you very much", "thank you so much", "good morning",
    "good afternoon", "good evening", "good night", "happy birthday", "merry christmas",
    "happy new year", "yes", "no", "okay", "of course", "maybe", "wow", "oh",
    "ah", "hmm", "hmmm", "hey", "i don't know",
}
QUESTIONS = {"why", "what", "who", "where", "when", "how", "really", "what happened"}


def standalone(role, core):
    if role == "menu" and core in MENU:
        return "menu"
    if role == "string" and core in LABELS:
        return "menu"
    if role == "say":
        words = core.strip(".!?… ").casefold()
        if words in PHRASES or (words in QUESTIONS and "?" in core):
            return "phrase"
    return None


def legacy_entries(data, language, code, entries):
    """Читаем оба прежних формата, не изменяя исходные файлы."""
    if not isinstance(data, dict):
        return
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        parts = key.split("|")
        if len(parts) == 5 and parts[0] == "v2" and parts[1] == language:
            source = parts[4]
            roles = ("say",) if parts[3] else ("menu",)
        elif len(parts) == 4 and parts[1] == code:  # сервис|ru|модель|текст
            source = parts[3]
            roles = ("menu", "say")
        elif len(parts) == 3 and parts[0] == language:
            source, roles = parts[2], ("menu", "say")
        elif len(parts) == 5 and parts[2] == language:
            source, roles = parts[4], ("menu", "say")
        else:
            continue
        for role in roles:
            kind = standalone(role, source)
            if not kind or not valid_plain(source, value):
                continue
            if code == "ru" and not re.search("[А-Яа-яЁё]", value):
                continue
            record(entries, "shared:" + digest(language, kind, source), value)


def valid_plain(source, value):
    return (isinstance(value, str) and value != source and value == value.strip()
            and any(c.isalpha() for c in value) and len(value) <= 3 * len(source) + 10
            and not re.search(r"[\[\]{}⟦⟧<>%\\\r\n\t]|^(?:ID)?\d+\s*:", value))


def digest(*parts):
    # Ключи не содержат путей, имён игр и разделителей из пользовательского текста.
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def keys(game, language, contextual, role, who, core, masked, tokens, neighbors):
    """Личный ключ учитывает только те правила глоссария, которые сработали."""
    exact = digest(language, contextual, role, who, core, masked, tokens)
    local = "local:" + digest(game, exact, neighbors)
    shared = None
    if not tokens and role != "extend":
        kind = standalone(role, core)
        if kind:
            shared = "shared:" + digest(language, kind, core)
        elif neighbors:
            shared = "shared:" + digest(exact, neighbors)
    return local, shared


def record(entries, key, value):
    # При разных вариантах не выбираем последний за пользователя.
    if key.startswith("shared:") and entries.get(key, value) != value:
        value = None
    entries[key] = value


class TranslationMemory:
    """Из SQLite читаются только совпадения. Запись пачками в потоке сохранения."""

    def __init__(self, path, log):
        self.path, self.log = Path(path), log
        self.db = None

    def __enter__(self):
        try:
            self.db = sqlite3.connect(self.path, timeout=2)
            self.db.execute("CREATE TABLE IF NOT EXISTS translations "
                            "(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID")
        except sqlite3.Error as exc:
            self.disable(exc)
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    def disable(self, exc):
        self.close()
        self.log("  ! Память переводов недоступна. Продолжаю без неё. %s" % exc)

    def get(self, key, default=None):
        if self.db is not None:
            try:
                # Одна транзакция чтения на все строки игры, без открытия
                # и освобождения файловой блокировки для каждого слова.
                if not self.db.in_transaction:
                    self.db.execute("BEGIN")
                row = self.db.execute("SELECT value FROM translations WHERE key=?", (key,)).fetchone()
                if row is not None:
                    return row[0]
            except sqlite3.Error as exc:
                self.disable(exc)
        return default

    def finish_lookup(self):
        if self.db is not None:
            self.db.commit()

    def save(self, changes):
        if self.db is not None and changes:
            try:
                with self.db:
                    self.db.executemany("""
                        INSERT INTO translations(key, value) VALUES (?, ?)
                        ON CONFLICT(key) DO UPDATE SET value = CASE
                            WHEN excluded.key LIKE 'local:%' OR translations.value = excluded.value
                            THEN excluded.value ELSE NULL END
                    """, changes.items())
            except sqlite3.Error as exc:
                self.disable(exc)
