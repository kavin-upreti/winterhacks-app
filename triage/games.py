"""Guess the injury: a reverse check. Patti secretly picks an injury; the player asks her real questions.

Each question splits the cards on the board: Patti answers it for her secret injury, and every card that
clearly answers it the other way turns face down. Every answer comes from the injury x question table the
real check uses (questions.csv + answers.csv), so the game makes no medical claim of its own.
"""

from dataclasses import dataclass

from triage import content, engine
from triage.wording import person

BOARD_SIZE = 12
MIN_QUESTIONS = 3  # why: a secret injury needs a few clear answers, or the round is a coin toss
SURE = {"y": engine.YES, "n": engine.NO}  # only clear cells count; "sometimes" would turn a card down wrongly


@dataclass(frozen=True)
class Ask:
    """One question the player can ask, and which injuries clearly answer yes or no to it."""

    id: str
    text: str
    yes: tuple[str, ...]
    no: tuple[str, ...]


def sure_answer(data: engine.Content, injury_id: str, question_id: str) -> str | None:
    """How someone with this injury answers the question, if the table is clear about it."""
    return SURE.get(data.cells.get((injury_id, question_id), ""))


def gate_open(data: engine.Content, injury_id: str, question: engine.Question) -> bool:
    """True when the question would actually be asked for this injury (its only_if parent answered the right way)."""
    if question.only_if is None:
        return True
    parent, needed = question.only_if
    return sure_answer(data, injury_id, parent) == needed


def question_asks(data: engine.Content) -> list[Ask]:
    """Patti's real questions, with the injuries that clearly answer each one."""
    asks = []
    for question in data.questions.values():
        yes, no = [], []
        for injury in data.injuries.values():
            answer = sure_answer(data, injury.id, question.id) if gate_open(data, injury.id, question) else None
            if answer == engine.YES:
                yes.append(injury.id)
            elif answer == engine.NO:
                no.append(injury.id)
        if yes and no:  # why: a question everyone answers the same way can never turn a card down
            asks.append(Ask(question.id, person(question.text, you=False), tuple(yes), tuple(no)))
    return asks


def category_asks(data: engine.Content) -> list[Ask]:
    """The first thing Patti asks, "what happened?", as yes/no questions: "Were they burned or scalded?"."""
    asks = []
    for category in content.categories().values():
        yes = tuple(i.id for i in data.injuries.values() if category.id in i.categories)
        no = tuple(i.id for i in data.injuries.values() if i.categories and category.id not in i.categories)
        if yes and no:
            asks.append(Ask(f"what_{category.id}", f"Did it happen like this: {category.label.lower()}?", yes, no))
    return asks


def playable(asks: list[Ask], injuries: list[engine.Injury]) -> list[str]:
    """Injuries that can be the secret: they have a clear answer to enough questions."""
    counts = {injury.id: 0 for injury in injuries}
    for ask in asks:
        for injury_id in (*ask.yes, *ask.no):
            if injury_id in counts:
                counts[injury_id] += 1
    return [injury_id for injury_id, n in counts.items() if n >= MIN_QUESTIONS]
