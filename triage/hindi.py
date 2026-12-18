"""Patti in Hindi: every English text on a page is swapped for its Hindi from data/hi.json.

hi.json is written by Amazon Bedrock (Nova Pro) with `python manage.py build_hindi`, then read and
corrected by a person. Pages never call Bedrock: text that isn't in hi.json yet stays English and is logged.
why not Amazon Translate: the hackathon's AWS account blocks it with an organisation policy.
why no live translation: a slow or failing Bedrock would hold up (or crash) the visitor's page.
"""

import html
import json
import logging
import re
import os
import tempfile
from functools import cache
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from django.utils.cache import patch_vary_headers

from triage.understand import bedrock

log = logging.getLogger(__name__)

CATALOG = Path(__file__).resolve().parent / "data" / "hi.json"
COOKIE = "lang"
# why: Nova 2 Lite (used for "tell us in your own words") mistranslated body parts ("toes" -> "hat"); Pro did not
TRANSLATE_MODEL = "apac.amazon.nova-pro-v1:0"
BATCH = 40  # texts per Nova call: small enough that the reply never hits the token limit
# why: comments are matched first and kept whole, so text inside them is never translated.
# Limit: an attribute value must not contain a raw ">" (Django escapes it in variables).
TAG = re.compile(r"(<!--.*?-->|<[^>]+>)", re.S)
TAG_NAME = re.compile(r"</?\s*([a-zA-Z0-9]+)")
# data-done = the cooling timer's "time's up" message, which is first-aid advice
ATTRS = re.compile(r'\b(placeholder|aria-label|data-done)="([^"]*)"')
HAS_WORDS = re.compile(r"[A-Za-z]{2,}")
SKIP_INSIDE = {"script", "style"}
VOID = {"br", "img", "input", "meta", "link", "hr", "source", "wbr"}

INSTRUCTIONS = """You translate the text of a first-aid web app from English into simple, everyday Hindi in Devanagari script, the way people in India talk.
Rules:
- Keep the medical meaning exactly. Never add, drop or soften advice.
- Keep numbers, times, phone numbers and these names as they are: Patti, Amazon, Bedrock, Polly, Nova, NHS, WHO, AIIMS, MoHFW, NCDC, St John Ambulance, Mayo Clinic, WhatsApp, Google Maps, ORS.
- English words that Indians normally use for things (doctor, hospital, cream, plaster, ice pack, X-ray, tetanus) may stay, written in Devanagari.
- Keep it short and plain. A short label stays a short label.
- Every part of the sentence must be translated: who or what each instruction is about must stay clear.
Use these everyday words:
- a burn (injury) = जली हुई जगह / जलना (NOT जलन, which means a burning feeling); burned = जल गया; scalded = गरम पानी या भाप से जल गया
- see a doctor = डॉक्टर को दिखाएं; go to a hospital = अस्पताल जाएं; care at home = घर पर देखभाल
- cut = कट; scrape/graze = छिलना; bruise = नील; sprain = मोच; blister = छाला; wound = घाव; bite = काटना / काटी हुई जगह; sting = डंक
- swelling = सूजन; bleeding = खून बहना; pus = मवाद; fever = बुखार; rabies = रेबीज; snake = सांप; scorpion = बिच्छू
- cool running water = ठंडा बहता पानी; cling film = प्लास्टिक रैप (क्लिंग फिल्म)
- myth = मिथक (गलत धारणा); fact = सच
- "Not sure" = पक्का नहीं पता
You get a JSON array of strings. Reply with ONLY a JSON array of the translations, the same length and in the same order."""

_reported: set[str] = set()  # missing texts already logged, so the log isn't flooded


def key(text: str) -> str:
    """How a text is looked up: unescaped, with runs of whitespace made single spaces."""
    return " ".join(html.unescape(text).split())


@cache
def catalog() -> dict[str, str]:
    """English -> Hindi, from hi.json (empty if the file isn't there yet)."""
    try:
        loaded = json.loads(CATALOG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        log.warning("no Hindi catalog at %s yet; run manage.py build_hindi", CATALOG)
        return {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        # why: a typo while hand-editing must not take every Hindi page down; English shows instead
        log.exception("hi.json is broken; showing English until it's fixed")
        return {}
    if not isinstance(loaded, dict):
        log.error("hi.json must be one JSON object of English -> Hindi")
        return {}
    return {en: hi for en, hi in loaded.items() if isinstance(hi, str) and hi.strip()}


NAME_SPELLINGS = ("पैटी", "पट्टि", "पट्टी")  # how Nova sometimes writes "Patti" in Devanagari


def keep_names(translations: dict[str, str]) -> dict[str, str]:
    """Write the app's name as "Patti" wherever the English has it.

    why: Nova often turns it into पैटी or पट्टी, and पट्टी is also the ordinary word for a bandage,
    so only texts whose English says "Patti" are changed.
    """
    fixed = {}
    for english, hindi_text in translations.items():
        if "Patti" in english:
            for spelling in NAME_SPELLINGS:
                hindi_text = hindi_text.replace(spelling, "Patti")
        fixed[english] = hindi_text
    return fixed


def save_catalog(translations: dict[str, str]) -> None:
    """Write hi.json in one step (temp file + rename), so a stopped run never leaves half a file."""
    text = json.dumps(dict(sorted(keep_names(translations).items())), ensure_ascii=False, indent=1) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=CATALOG.parent, suffix=".tmp", delete=False) as out:
        out.write(text)
    os.replace(out.name, CATALOG)


def to_hindi(text: str) -> str:
    """One text in Hindi from the catalog, or the English if it isn't there (used for read-aloud)."""
    return known(key(text)) or text


def known(text_key: str) -> str | None:
    return catalog().get(text_key)


def ask_nova(texts: list[str]) -> list[str]:
    """Translate a list of texts with Nova (only build_hindi calls this). Raises ValueError for an unusable reply."""
    try:
        reply = bedrock().converse(
            modelId=TRANSLATE_MODEL,
            system=[{"text": INSTRUCTIONS}],
            messages=[{"role": "user", "content": [{"text": json.dumps(texts, ensure_ascii=False)}]}],
            inferenceConfig={"maxTokens": 5000, "temperature": 0},
        )
    except NoCredentialsError:
        bedrock.cache_clear()  # why: same as understand.ask_model: a client made before `aws login` never recovers
        raise
    try:
        raw = reply["output"]["message"]["content"][0]["text"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Nova's reply had no text") from error
    # why: models sometimes add ```json fences or a note around the array, so read just the first array
    try:
        translated, _ = json.JSONDecoder().raw_decode(raw[raw.find("["):])
    except json.JSONDecodeError as error:
        raise ValueError("Nova's reply wasn't JSON") from error
    if not isinstance(translated, list) or len(translated) != len(texts) or not all(isinstance(t, str) for t in translated):
        raise ValueError(f"Nova returned {len(translated) if isinstance(translated, list) else 'no'} texts for {len(texts)}")
    return translated


def translate_many(texts: list[str]) -> dict[str, str]:
    """Translate texts in batches. Returns what worked; whatever still fails is logged and left out."""
    done: dict[str, str] = {}
    for start in range(0, len(texts), BATCH):
        done.update(translate_batch(texts[start:start + BATCH]))
    return done


def translate_batch(batch: list[str]) -> dict[str, str]:
    """One Nova call; if the reply doesn't line up, try each half on its own.

    why: Nova now and then merges or drops one item in a long list, which would otherwise waste the whole batch.
    """
    try:
        return dict(zip(batch, ask_nova(batch), strict=True))
    except ValueError as error:
        if len(batch) == 1:
            log.warning("Hindi translation failed for one text: %s", error)
            return {}
        middle = len(batch) // 2
        return {**translate_batch(batch[:middle]), **translate_batch(batch[middle:])}
    except (BotoCoreError, ClientError) as error:
        log.warning("Hindi translation of %d texts failed: %s", len(batch), type(error).__name__)
        return {}


def texts_in(page: str) -> list[str]:
    """Every text on the page that should be translated (as lookup keys), in order, without repeats."""
    found: dict[str, None] = {}
    for _, piece in walk(page):
        if piece.startswith("<"):
            for attr in ATTRS.finditer(piece):
                if has_words(attr.group(2)):
                    found.setdefault(key(attr.group(2)))
        else:
            found.setdefault(key(piece))
    return list(found)


def walk(page: str):
    """Yield (index, piece) for each translatable piece: text between tags, or a tag with translatable attributes.

    Skips <script>/<style> and anything inside an element marked translate="no".
    """
    parts = TAG.split(page)
    skip_until: list[str] = []  # names of open elements we're skipping inside
    for index, part in enumerate(parts):
        if part.startswith("<"):
            name_match = TAG_NAME.match(part)
            name = name_match.group(1).lower() if name_match else ""
            closing = part.startswith("</")
            if skip_until:
                if closing and name == skip_until[-1]:
                    skip_until.pop()
                elif not closing and name == skip_until[-1] and not part.endswith("/>"):
                    skip_until.append(name)  # why: a nested element with the same name must close first
                continue
            if part.startswith("<!--") or closing:
                continue
            if 'translate="no"' in part or name in SKIP_INSIDE:
                if name not in VOID and not part.endswith("/>"):
                    skip_until.append(name)
                continue
            if any(has_words(attr.group(2)) for attr in ATTRS.finditer(part)):
                yield index, part
        elif not skip_until and has_words(part):
            yield index, part


def has_words(text: str) -> bool:
    """True when the text, once unescaped, has real words in it (not just &nbsp; or a dot)."""
    return bool(HAS_WORDS.search(key(text)))


def swap(text: str, table: dict[str, str]) -> str:
    """Replace one text with its Hindi, keeping the whitespace around it. Unknown text stays English."""
    hindi = table.get(key(text))
    if not hindi:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    return f"{lead}{html.escape(hindi, quote=False)}{trail}"


def swap_attrs(tag: str, table: dict[str, str]) -> str:
    """Swap the values of the translatable attributes inside one tag (and only those attributes)."""
    def one(match: re.Match) -> str:
        hindi = table.get(key(match.group(2)))
        return f'{match.group(1)}="{html.escape(hindi)}"' if hindi else match.group(0)
    return ATTRS.sub(one, tag)


def translate_page(page: str) -> str:
    """The page with every English text swapped for its Hindi from hi.json. Missing text stays English."""
    keys = texts_in(page)
    table = {k: known(k) for k in keys if known(k)}
    missing = [k for k in keys if k not in table and k not in _reported]
    if missing:
        # why: a set add is safe enough across threads here; at worst a text is logged twice
        _reported.update(missing)
        log.warning("no Hindi for %d texts (run manage.py build_hindi): %s", len(missing), missing[:5])
    parts = TAG.split(page)
    for index, piece in walk(page):
        parts[index] = swap_attrs(piece, table) if piece.startswith("<") else swap(piece, table)
    return "".join(parts).replace('<html lang="en">', '<html lang="hi">', 1)


class HindiMiddleware:
    """Turns finished HTML pages into Hindi when the visitor chose Hindi (the "lang" cookie)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # why: the same address shows English or Hindi depending on the cookie, so caches must not mix them up
        patch_vary_headers(response, ["Cookie"])
        wants_hindi = request.COOKIES.get(COOKIE) == "hi"
        is_page = response.status_code == 200 and "text/html" in response.get("Content-Type", "")
        if wants_hindi and is_page and not response.streaming:
            response.content = translate_page(response.content.decode("utf-8")).encode("utf-8")
            if response.has_header("Content-Length"):
                response["Content-Length"] = str(len(response.content))
        return response
