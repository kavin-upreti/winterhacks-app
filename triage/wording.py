"""Speak to the right person: "your burn" when it's you, "their burn" when it's someone else.

Texts in the CSV files write {they}, {them}, {their} or {themselves} wherever the hurt person is meant.
why: "they" and "you" take the same verb form in English ("they feel" / "you feel"), so one sentence
works both ways. A capital first letter ({They}) gives a capital result ("You").
"""

import re

# placeholder -> (when it's the user, when it's someone else)
PERSON_WORDS = {
    "they": ("you", "they"),
    "them": ("you", "them"),
    "their": ("your", "their"),
    "themselves": ("yourself", "themselves"),
}
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def person(text: str, you: bool) -> str:
    """Fill in the person placeholders, e.g. "Is {their} arm hurt?" -> "Is your arm hurt?"."""

    def fill(match: re.Match) -> str:
        word = match.group(1)
        you_form, they_form = PERSON_WORDS[word.lower()]
        filled = you_form if you else they_form
        return filled.capitalize() if word[0].isupper() else filled

    return PLACEHOLDER.sub(fill, text)


def check_placeholders(text: str, where: str) -> None:
    """Fail loudly on a typo like {thier}, instead of showing it to someone who's hurt."""
    for word in PLACEHOLDER.findall(text):
        if word.lower() not in PERSON_WORDS:
            raise ValueError(f"{where}: unknown placeholder {{{word}}} (use {', '.join(PERSON_WORDS)})")
    if "{" in PLACEHOLDER.sub("", text) or "}" in PLACEHOLDER.sub("", text):
        raise ValueError(f"{where}: a {{ or }} doesn't form a placeholder like {{their}}")


def is_you(request) -> dict:
    """Template context: `you` is True when the user said they are the one who's hurt."""
    return {"you": request.session.get("flow", {}).get("who") == "me"}
