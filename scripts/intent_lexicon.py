#!/usr/bin/env python3
"""Shared intent-lexicon resolution (import-only, no CLI).

The lexicon maps theme label -> list of lowercased substrings matched against
user prompts. DEFAULTS are deliberately generic bilingual en/ru; a personal
{label: [substrings]} dict in data/intents.json (or wherever HPM_INTENTS
points) REPLACES them — your recurring asks have your vocabulary.

Used by score.py (bucketing), lexicon_gaps.py (blind-spot digest) and the
merge_intents tool (assisted-run answer merge), so all three always agree on
what the current lexicon is.
"""
import json, os

DEFAULTS = {
    "deploy":        ["деплой", "deploy", "выкат", "задепло", "ship it", "в прод",
                      "to prod"],
    "release/tag":   ["релиз", "release", "тэг", "тег", "запушь", "tag and push",
                      "changelog"],
    "fix-ci":        ["github actions", "гитхаб экшн", "workflow", "пайплайн",
                      "ci fail", "ci is red", "ci упал", "почини ci"],
    "fix-tests":     ["тесты падают", "тест падает", "почини тесты", "failing test",
                      "tests fail", "test fails", "flaky"],
    "db-migration":  ["миграци", "migration", "alembic", "schema change"],
    "write-content": ["пост ", "статью", "статья", "draft", "черновик", "blog",
                      "блог"],
    "save-memory":   ["в память", "запиши", "обнови память", "сохрани", "remember this"],
    "research-repo": ["проанализ", "глянь репу", "research", "собери отчёт",
                      "что думаешь насчёт", "analyze this repo"],
    "build-asset":   ["gif", "демо", "слайд", "диаграмм", "favicon", "фавикон",
                      "logo", "логотип", "screenshot", "скриншот"],
}


def lexicon_path():
    return os.environ.get("HPM_INTENTS", "data/intents.json")


def load():
    """Return (lexicon, source_path). source_path is None when the built-in
    DEFAULTS are in effect (no personal file found)."""
    path = lexicon_path()
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8")), path
    return dict(DEFAULTS), None
