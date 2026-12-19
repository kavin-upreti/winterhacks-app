"""The tables the screens need besides the akinator's: categories and danger checks."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from triage.engine import load_content, read_csv
from triage.wording import check_placeholders


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    do_now: str  # the one thing to do right away, shown as soon as they pick this
    photo_helps: bool
    given: tuple[tuple[str, str], ...] = ()  # answers this category implies, e.g. (("cut_q", "yes"),)


@dataclass(frozen=True)
class DangerCheck:
    id: str
    text: str
    categories: tuple[str, ...]  # ("*",) = asked for every category
    while_waiting: str  # what to do until help arrives, shown on the emergency page
    source: str  # where the advice comes from
    injury: str  # the injury a "yes" means, ruled out when they say "no" ("" = none)
    hint: str = ""  # a short "how to tell" line under the question, so fewer people need "Not sure"


@cache
def categories() -> dict[str, Category]:
    found = {}
    for row in read_csv("categories.csv"):
        check_placeholders(row["label"], f"categories.csv: {row['id']} label")
        check_placeholders(row["do_now"], f"categories.csv: {row['id']} do_now")
        given = tuple(tuple(pair.split("=")) for pair in (row.get("given") or "").split("|") if pair)
        questions = load_content().questions
        for pair in given:
            if len(pair) != 2 or pair[0] not in questions or pair[1] not in ("yes", "no", "not_sure"):
                raise ValueError(f"categories.csv: {row['id']} given must look like question=yes, not {pair!r}")
        found[row["id"]] = Category(row["id"], row["label"], row["do_now"], row["photo_helps"] == "yes", given)
    # why: a typo in ask_in would silently stop a question from ever being asked
    for question in load_content().questions.values():
        if unknown := set(question.ask_in) - set(found):
            raise ValueError(f"questions.csv: {question.id} ask_in has unknown categories {sorted(unknown)}")
    return found


@cache
def danger_checks() -> list[DangerCheck]:
    checks = [
        DangerCheck(
            row["id"], row["text"], tuple(row["categories"].split("|")), row["while_waiting"], row["source"],
            row.get("injury") or "", (row.get("hint") or "").strip(),
        )
        for row in read_csv("danger.csv")
    ]
    # why: fail loudly on typos, so a danger question is never silently skipped
    known = set(categories()) | {"*"}
    seen = set()
    for check in checks:
        if check.id in seen:
            raise ValueError(f"danger.csv: {check.id} appears twice")
        seen.add(check.id)
        check_placeholders(check.text, f"danger.csv: {check.id} text")
        check_placeholders(check.while_waiting, f"danger.csv: {check.id} while_waiting")
        check_placeholders(check.hint, f"danger.csv: {check.id} hint")
        if not check.text.strip() or not check.while_waiting.strip():
            raise ValueError(f"danger.csv: {check.id} needs both text and while_waiting")
        if unknown := set(check.categories) - known:
            raise ValueError(f"danger.csv: {check.id} has unknown categories {sorted(unknown)}")
        if check.injury and check.injury not in load_content().injuries:
            raise ValueError(f"danger.csv: {check.id} points to unknown injury {check.injury!r}")
    return checks


def danger_checks_for(category: str) -> list[DangerCheck]:
    """The danger questions to ask after this category."""
    return [check for check in danger_checks() if "*" in check.categories or category in check.categories]


@dataclass(frozen=True)
class Source:
    """One official page our medical lines come from (sources.csv)."""

    key: str
    short: str  # the label shown next to a line, e.g. "NHS" or "St John"
    publisher: str
    title: str
    url: str


@cache
def sources() -> dict[str, Source]:
    found = {}
    for row in read_csv("sources.csv"):
        if not row["url"].startswith("https://") or row["key"] in found:
            raise ValueError(f"sources.csv: {row['key']!r} needs an https link and a unique key")
        found[row["key"]] = Source(row["key"], row["short"], row["publisher"], row["title"], row["url"])
    return found


def source_for(key: str, where: str) -> Source:
    """The source behind a line. why: fail loudly, so no medical line can ship without one."""
    found = sources().get(key)
    if found is None:
        raise ValueError(f"{where}: unknown or missing source {key!r} (add it to sources.csv)")
    return found


class Step(str):
    """One line of advice that remembers where it comes from (step.source).

    why: a str subclass, so every place that already treats a step as plain text (templates, speech, tests) keeps working
    """

    source: Source

    def __new__(cls, text: str, source: Source) -> "Step":
        step = super().__new__(cls, text)
        step.source = source
        return step


def unique_sources(steps) -> tuple[Source, ...]:
    """The sources behind these lines, each once, in the order they first appear."""
    return tuple(dict.fromkeys(step.source for step in steps if isinstance(step, Step)))


STEP_KINDS = ("do", "dont", "note")


@dataclass(frozen=True)
class Advice:
    """What to do for one advice group (e.g. every small burn), shown on the result and injury pages."""

    do: tuple[Step, ...]
    dont: tuple[Step, ...]
    note: Step | str  # "" when the group has no note
    sources: tuple[Source, ...]  # every source behind the lines above

    @property
    def source(self) -> str:
        """The main source's link (the first step's)."""
        return self.sources[0].url


@cache
def advice() -> dict[str, Advice]:
    """steps.csv, grouped by advice group. Groups with no rows yet simply have no entry."""
    groups = {injury.advice_group for injury in load_content().injuries.values()}
    collected: dict[str, dict[str, list[Step]]] = {}
    for number, row in enumerate(read_csv("steps.csv"), start=2):
        group, kind, text = row["advice_group"], row["kind"], row["text"].strip()
        where = f"steps.csv line {number}"
        # why: fail loudly, so a typo never silently drops a first-aid step
        if group not in groups:
            raise ValueError(f"{where}: unknown advice group {group!r}")
        if kind not in STEP_KINDS:
            raise ValueError(f"{where}: kind must be one of {STEP_KINDS}, not {kind!r}")
        if not text:
            raise ValueError(f"{where}: empty text")
        check_placeholders(text, where)
        step = Step(text, source_for(row["source"], where))
        collected.setdefault(group, {kind: [] for kind in STEP_KINDS})[kind].append(step)
    result = {}
    for group, kinds in collected.items():
        if not kinds["do"] or len(kinds["note"]) > 1:
            raise ValueError(f"steps.csv: {group} needs at least one 'do' step and at most one note")
        every = kinds["do"] + kinds["dont"] + kinds["note"]
        result[group] = Advice(tuple(kinds["do"]), tuple(kinds["dont"]), kinds["note"][0] if kinds["note"] else "", unique_sources(every))
    return result


# why: the order and headings of the deeper sections on each injury's guide page
GUIDE_SECTIONS = {
    "looks": "How to tell",
    "heal": "Healing and aftercare",
    "care": "Who needs extra care",
    "prevent": "How to prevent it",
    "know": "Good to know",
}


@cache
def guide() -> dict[str, dict[str, tuple[Step, ...]]]:
    """guide.csv: the deeper sections per injury, {injury id: {section: lines}}. A row can list several injuries."""
    injuries = load_content().injuries
    collected: dict[str, dict[str, list[Step]]] = {}
    for number, row in enumerate(read_csv("guide.csv"), start=2):
        where = f"guide.csv line {number}"
        ids = [i for i in row["injuries"].split("|") if i]
        if not ids or (unknown := [i for i in ids if i not in injuries]):
            raise ValueError(f"{where}: unknown or missing injuries {row['injuries']!r}")
        if row["section"] not in GUIDE_SECTIONS or not row["text"].strip():
            raise ValueError(f"{where}: section must be one of {tuple(GUIDE_SECTIONS)}, with text")
        check_placeholders(row["text"], where)
        step = Step(row["text"].strip(), source_for(row["source"], where))
        for injury_id in ids:
            collected.setdefault(injury_id, {}).setdefault(row["section"], []).append(step)
    return {
        injury_id: {section: tuple(sections[section]) for section in GUIDE_SECTIONS if section in sections}
        for injury_id, sections in collected.items()
    }


WHERE_CATEGORIES = ("fell", "hit")  # categories that ask "Where does it hurt?" before the questions


@dataclass(frozen=True)
class Place:
    id: str
    label: str
    given: tuple[tuple[str, str], ...]  # the answers this choice gives, e.g. (("head_hit", "yes"), ...)


@cache
def places() -> dict[str, Place]:
    """where.csv: the "Where does it hurt?" choices for falls and hits."""
    questions = load_content().questions
    found = {}
    for row in read_csv("where.csv"):
        given = tuple(tuple(pair.split("=")) for pair in row["given"].split("|") if pair)
        for pair in given:
            if len(pair) != 2 or pair[0] not in questions or pair[1] not in ("yes", "no", "not_sure"):
                raise ValueError(f"where.csv: {row['id']} given must look like question=yes, not {pair!r}")
        check_placeholders(row["label"], f"where.csv: {row['id']} label")
        found[row["id"]] = Place(row["id"], row["label"], given)
    return found


@dataclass(frozen=True)
class Timer:
    """A countdown for a timed first-aid step, e.g. 20 minutes of cool water on a burn."""

    minutes: int
    label: str  # what to keep doing while it runs
    done: str  # what to say when it ends


@cache
def timers() -> dict[str, Timer]:
    """Timers by advice group. why: each one repeats a time already in that group's own steps (steps.csv)."""
    found = {}
    for row in read_csv("timers.csv"):
        group = row["advice_group"]
        if group not in advice():
            raise ValueError(f"timers.csv: unknown advice group {group!r}")
        minutes = int(row["minutes"])
        if not 1 <= minutes <= 60:
            raise ValueError(f"timers.csv: {group} minutes must be 1-60, not {minutes}")
        found[group] = Timer(minutes, row["label"], row["done"])
    return found


MYTH_TOPICS = {
    "burns": "Burns",
    "cuts": "Cuts and nosebleeds",
    "bites": "Bites and stings",
    "falls": "Falls, sprains and teeth",
    "cold": "Cold and winter",
    "everyday": "Everyday emergencies",
}


@dataclass(frozen=True)
class Myth:
    topic: str
    claim: str
    is_myth: bool
    explain: str  # the real advice, in the source's own terms
    source: str


@cache
def myths() -> list[Myth]:
    """The myth-buster cards. why: every answer repeats what its source page says, nothing more."""
    found = []
    for row in read_csv("myths.csv"):
        if row["topic"] not in MYTH_TOPICS or row["answer"] not in ("myth", "fact"):
            raise ValueError(f"myths.csv: bad topic or answer in {row['claim']!r}")
        if not row["source"].startswith("https://"):
            raise ValueError(f"myths.csv: {row['claim']!r} needs a source link")
        found.append(Myth(row["topic"], row["claim"], row["answer"] == "myth", row["explain"], row["source"]))
    return found


@dataclass(frozen=True)
class KitItem:
    id: str  # for the browser to remember what's ticked
    section: str  # "kit" or "medicine"
    item: str
    brands: str  # common Indian brands, as examples ("" = none)
    look_for: str  # the ingredient to look for on any brand's label ("" = none)
    why: str
    source: str


@cache
def kit() -> list[KitItem]:
    """What to keep at home, from NHS and WHO lists. why: Patti never names a dose; the packet and chemist do."""
    found = []
    # why: ids are fixed names, not row numbers, so saved ticks stay on the right item when rows move
    for row in read_csv("kit.csv"):
        if row["section"] not in ("kit", "medicine") or not row["source"].startswith("https://") or not row["id"]:
            raise ValueError(f"kit.csv: bad id, section or source for {row['item']!r}")
        found.append(KitItem(row["id"], row["section"], row["item"], row["brands"], row["look_for"], row["why"], row["source"]))
    if len({item.id for item in found}) != len(found):
        raise ValueError("kit.csv: ids must be unique")
    return found


@dataclass(frozen=True)
class About:
    """The "what is this?" part of a result: a plain description and what they'll need from home."""

    what_it_is: Step
    need: tuple[KitItem, ...]


@cache
def about() -> dict[str, About]:
    """about.csv by advice group. why: each line only restates that group's own source in plainer words."""
    groups = {injury.advice_group for injury in load_content().injuries.values()}
    items = {item.id: item for item in kit()}
    found = {}
    for row in read_csv("about.csv"):
        group = row["advice_group"]
        if group not in groups or group in found:
            raise ValueError(f"about.csv: unknown or repeated advice group {group!r}")
        check_placeholders(row["what_it_is"], f"about.csv: {group}")
        need_ids = [i for i in (row.get("need") or "").split("|") if i]
        if unknown := [i for i in need_ids if i not in items]:
            raise ValueError(f"about.csv: {group} needs unknown kit items {unknown}")
        what_it_is = Step(row["what_it_is"].strip(), source_for(row["source"], f"about.csv: {group}"))
        found[group] = About(what_it_is, tuple(items[i] for i in need_ids))
    return found


@dataclass(frozen=True)
class Photo:
    """A real photo for an injury's guide page, with its credit and licence (photos.csv)."""

    file: str  # under static/, e.g. "triage/photos/bruise.jpg"
    caption: str
    credit: str  # who made it
    licence: str  # e.g. "CC BY-SA 4.0"
    licence_url: str
    page: str  # where it came from
    graphic: bool  # why: blurred until tapped, so nobody sees a wound they didn't choose to see


STATIC_DIR = Path(__file__).resolve().parent / "static"


@cache
def photos() -> dict[str, tuple[Photo, ...]]:
    """photos.csv by injury id, in the order listed (the first is the main one)."""
    injuries = load_content().injuries
    found: dict[str, list[Photo]] = {}
    for number, row in enumerate(read_csv("photos.csv"), start=2):
        if row["injury"] not in injuries or not row["page"].startswith("https://") or not row["licence"]:
            raise ValueError(f"photos.csv line {number}: needs a known injury, a licence and an https source page")
        if not row["licence_url"].startswith("https://") or row["graphic"] not in ("yes", "no"):
            # why: a typo like "Yes" would silently show a wound unblurred
            raise ValueError(f"photos.csv line {number}: licence_url must be https and graphic must be yes or no")
        if not (STATIC_DIR / row["file"]).is_file():
            raise ValueError(f"photos.csv line {number}: {row['file']} is not in triage/static/")
        found.setdefault(row["injury"], []).append(Photo(
            row["file"], row["caption"], row["credit"], row["licence"], row["licence_url"], row["page"], row["graphic"] == "yes",
        ))
    return {injury: tuple(items) for injury, items in found.items()}
