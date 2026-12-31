import json
import re
from functools import lru_cache
from pathlib import Path

VALID_LANGUAGES = {"RU", "KZ", "EN"}


@lru_cache(maxsize=1)
def dictionary():
    path = Path(__file__).with_name("frontend") / "src" / "translations.json"
    return json.loads(path.read_text(encoding="utf-8"))


def language_code(value):
    return value if value in VALID_LANGUAGES else "RU"


def request_language(request):
    return language_code(request.query_params.get("uiLanguage") or request.cookies.get("observation_ui_language"))


def translate(source, language, *args):
    key = source.strip()
    translated = dictionary().get(key, {}).get(language, key)
    def replace(match):
        index = int(match.group(1))
        return str(args[index]) if index < len(args) else match.group(0)
    return re.sub(r"\{(\d+)\}", replace, translated)
