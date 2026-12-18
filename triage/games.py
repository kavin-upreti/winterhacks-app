"""Guess the injury: Patti's question flow in reverse.

Patti picks an injury and shows how someone with it would answer her own questions, one clue at a time;
the player guesses which injury it is. Every clue comes from the injury x question table the real check
uses (questions.csv + answers.csv), so the game makes no medical claim of its own.
"""

import random
from dataclasses import dataclass

from triage import engine
from triage.wording import person

MAX_CLUES = 4
MAX_OPTIONS = 4
MIN_CLUES = 2  # why: one clue alone is a coin toss; such injuries are left out of the game
# why: picking can need one clue per rival; with more rivals than clues a needed clue could be cut
assert MAX_OPTIONS - 1 <= MAX_CLUES
SURE = {"y": engine.YES, "n": engine.NO}  # only clear cells make clues; "sometimes" would mislead


@dataclass(frozen=True)
class Clue:
    question_id: str
    question: str
    answer: str  # engine.YES or engine.NO


@dataclass(frozen=True)
class Option:
    id: str
    name: str  # without a "(…)" hint when that stays unique, e.g. "Small burn", not "Small burn (no blisters)"


@dataclass(frozen=True)
class Puzzle:
    answer: engine.Injury
    clues: tuple[Clue, ...]
    options: tuple[Option, ...]  # includes the answer, shuffled


def sure_answer(data: engine.Content, injury_id: str, question_id: str) -> str | None:
    """How someone with this injury answers the question, if the table is clear about it."""
    return SURE.get(data.cells.get((injury_id, question_id), ""))


def gate_open(data: engine.Content, injury_id: str, question: engine.Question) -> bool:
    """True when the question would actually be asked for this injury (its only_if parent answered the right way)."""
    if question.only_if is None:
        return True
    parent, needed = question.only_if
    return sure_answer(data, injury_id, parent) == needed


def all_clues(data: engine.Content, injury: engine.Injury) -> list[tuple[str, Clue]]:
    """(question id, clue) for every question the table answers clearly for this injury."""
    found = []
    for question in data.questions.values():
        mine = sure_answer(data, injury.id, question.id)
        if mine is not None and gate_open(data, injury.id, question):
            found.append((question.id, Clue(question.id, person(question.text, you=False), mine)))
    return found


def rules_out(data: engine.Content, rival: engine.Injury, question_id: str, clue: Clue) -> bool:
    """True when the rival clearly answers this question the other way."""
    theirs = sure_answer(data, rival.id, question_id)
    return theirs is not None and theirs != clue.answer


def pick_clues(data: engine.Content, clues: list[tuple[str, Clue]], rivals: list[engine.Injury]) -> list[Clue]:
    """Clues that together rule out every rival, then extra helpful ones, up to MAX_CLUES.

    why: with all clues shown the answer must be the only option left, or the puzzle is unfair.
    """
    chosen: list[tuple[str, Clue]] = []
    left = list(rivals)
    while left:
        best = max(clues, key=lambda qc: sum(rules_out(data, r, *qc) for r in left))
        if not any(rules_out(data, r, *best) for r in left):
            break
        chosen.append(best)
        left = [r for r in left if not rules_out(data, r, *best)]
    # why: yes-clues ("there are blisters") are more fun than no-clues, so extras prefer them
    extras = sorted((qc for qc in clues if qc not in chosen and any(rules_out(data, r, *qc) for r in rivals)),
                    key=lambda qc: qc[1].answer != engine.YES)
    return [clue for _, clue in chosen + extras[:max(0, MAX_CLUES - len(chosen))]]


def in_gate_order(data: engine.Content, clues: list[Clue], all_found: list[tuple[str, Clue]]) -> list[Clue]:
    """Put each follow-up question after the question it follows up, adding that parent clue if it's missing.

    why: "Has any blister burst?" makes no sense before (or without) "Are there any blisters?".
    """
    by_id = dict(all_found)
    ordered: list[Clue] = []

    def place(clue: Clue) -> None:
        if clue in ordered:
            return
        gate = data.questions[clue.question_id].only_if
        if gate and gate[0] in by_id:
            place(by_id[gate[0]])
        ordered.append(clue)

    for clue in clues:
        place(clue)
    return ordered


def short_names(injuries: list[engine.Injury]) -> list[Option]:
    """Option names without the bracketed hint, unless two would then look the same."""
    short = [injury.name.split(" (")[0] for injury in injuries]
    unique = len(set(short)) == len(short)
    return [Option(injury.id, name if unique else injury.name) for injury, name in zip(injuries, short)]


def puzzles(seed: int | None = None) -> list[Puzzle]:
    """One puzzle per injury that has enough clues, against rivals from the same 'what happened' group."""
    rng = random.Random(seed)
    data = engine.load_content()
    made = []
    for injury in data.injuries.values():
        if not injury.categories:
            continue
        clues = all_clues(data, injury)
        # only rivals the table can tell apart from this injury
        group = [
            other for other in data.injuries.values()
            if other.id != injury.id and injury.categories[0] in other.categories
            and any(rules_out(data, other, *qc) for qc in clues)
        ]
        rivals = rng.sample(group, min(len(group), MAX_OPTIONS - 1))
        picked = pick_clues(data, clues, rivals)
        if not rivals or len(picked) < MIN_CLUES:
            continue
        rng.shuffle(picked)
        options = [injury, *rivals]
        rng.shuffle(options)
        made.append(Puzzle(injury, tuple(in_gate_order(data, picked, clues)), tuple(short_names(options))))
    return made
