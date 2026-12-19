"""Speak to the right person: "your burn" when it's you, "their burn" when it's someone else.

Texts in the CSV files write {they}, {them}, {their} or {themselves} wherever the hurt person is meant.
why: "they" and "you" take the same verb form in English ("they feel" / "you feel"), so one sentence
works both ways. A capital first letter ({They}) gives a capital result ("You").

{part|fallback} names the hurt body part when their own words said it ("your ankle"), and is the
fallback text otherwise ("the arm or leg"). {Part|It} gives a capital result.
"""

import re
from dataclasses import dataclass

# placeholder -> (when it's the user, when it's someone else)
PERSON_WORDS = {
    "they": ("you", "they"),
    "them": ("you", "them"),
    "their": ("your", "their"),
    "themselves": ("yourself", "themselves"),
}
PLACEHOLDER = re.compile(r"\{(\w+)\}")
PART_PLACEHOLDER = re.compile(r"\{([Pp]art)\|([^{}|]+)\}")

# body parts their words may name -> the where.csv place they belong to
# why: a fixed list, so the model can only ever put one of these words on the page
PARTS = {
    "ankle": "leg", "knee": "leg", "foot": "leg", "toe": "leg", "heel": "leg", "thigh": "leg", "leg": "leg",
    "wrist": "arm", "elbow": "arm", "hand": "arm", "finger": "arm", "thumb": "arm", "shoulder": "arm", "arm": "arm",
}
SIDES = ("left", "right")


@dataclass(frozen=True)
class Speaker:
    """Who the words are for ("you" or "they"), and the hurt part when their words named it."""

    you: bool
    part: str = ""

    def __bool__(self) -> bool:
        # why: templates already do {% if you %}; this keeps that meaning "the user is the one who's hurt"
        return self.you


def person(text: str, you: "bool | Speaker") -> str:
    """Fill in the placeholders, e.g. "Is {their} arm hurt?" -> "Is your arm hurt?"."""
    part = getattr(you, "part", "")

    def fill(match: re.Match) -> str:
        word = match.group(1)
        you_form, they_form = PERSON_WORDS[word.lower()]
        filled = you_form if you else they_form
        return filled.capitalize() if word[0].isupper() else filled

    def fill_part(match: re.Match) -> str:
        filled = f"{'your' if you else 'their'} {part}" if part in PARTS else match.group(2)
        return filled[0].upper() + filled[1:] if match.group(1) == "Part" else filled

    return PLACEHOLDER.sub(fill, PART_PLACEHOLDER.sub(fill_part, text))


def part_phrase(you: bool, part: str, side: str = "") -> str:
    """'your left ankle' / 'their knee', or "" when no part is known."""
    if part not in PARTS:
        return ""
    words = ["your" if you else "their", side if side in SIDES else "", part]
    return " ".join(word for word in words if word)


def check_placeholders(text: str, where: str) -> None:
    """Fail loudly on a typo like {thier}, instead of showing it to someone who's hurt."""
    text = PART_PLACEHOLDER.sub("", text)
    for word in PLACEHOLDER.findall(text):
        if word.lower() not in PERSON_WORDS:
            raise ValueError(f"{where}: unknown placeholder {{{word}}} (use {', '.join(PERSON_WORDS)})")
    if "{" in PLACEHOLDER.sub("", text) or "}" in PLACEHOLDER.sub("", text):
        raise ValueError(f"{where}: a {{ or }} doesn't form a placeholder like {{their}}")


def is_you(request) -> dict:
    """Template context: `you` is true when the user is the one who's hurt, and carries the part they named."""
    flow = request.session.get("flow", {})
    return {"you": Speaker(flow.get("who") == "me", flow.get("part") or "")}
