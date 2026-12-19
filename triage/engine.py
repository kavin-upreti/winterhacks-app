"""The akinator: works out what to do about an injury by asking the most useful questions.

Built on the project author's own earlier akinator idea (scores, contenders, ask what splits them, stop when sure), changed for
first aid:
  * scores start from "what happened?" and the photo
  * it tells ADVICE apart, not injury names (two burns with the same first aid need no more questions)
  * urgency = the worst injury that is still plausible, never just the top match
  * warning signs carry seriousness points that ADD UP (several small signs together = see a doctor);
    they are always asked; "not sure" counts in full for hospital-level signs, as a third for the others

Pure Python, no Django, so it can be played and tested in the terminal. A `Check` holds only plain
values (dicts, strings, numbers), so the web app can keep it in the visitor's session.
"""

import csv
import math
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from triage.wording import check_placeholders

DATA_DIR = Path(__file__).resolve().parent / "data"

YES, NO, NOT_SURE = "yes", "no", "not_sure"
URGENCY_ORDER = ("home", "doctor_today", "hospital_now")

# Table cell -> chance that someone with this injury answers "yes".
# why: never 0 or 1, so one wrong tap can't knock the right injury out for good
CHANCE_OF_YES = {"y": 0.9, "s": 0.5, "n": 0.1, "": 0.5}

CATEGORY_BOOST = 5.0  # injuries in the chosen "what happened?" category start this many times higher
PHOTO_STRENGTH = {True: 3.0, False: 1.0}  # how much the photo counts when it was sure / unsure
KNOWN_OTHERS = 0.001  # when they told us the injury (e.g. "a dog bit me"), everything else starts this low
RULED_OUT = 0.01  # an injury they said "no" to in the danger step (e.g. "was it electricity?") starts this low
# still in the running = score at least 25% of the leader's.
# why: must be above 1 / CATEGORY_BOOST, or every injury outside the chosen category stays a contender
CONTENDER_CUT = 0.25
STOP_SHARE = 0.85  # stop once one advice holds 85% of the total score
PLAUSIBLE_SHARE = 0.10  # anything with at least a 10% share counts for urgency and "could also be"
MAX_QUESTIONS = 8  # most questions asked to tell injuries apart (urgency questions are extra)
MIN_GAIN = 0.01  # a question that clears up less than this isn't worth the user's time
NO_MATCH_AFTER = 2  # this many answers contradicting even the best match = "we don't know this one"
# Seriousness points needed for each urgency level (a warning sign worth 6 alone = hospital now)
POINTS_FOR = {"doctor_today": 3, "hospital_now": 6}
# why: "not sure" about a doctor-level sign counts for a third of its points, so one doubt alone
# doesn't send someone to a doctor for a scrape (it's listed under "see a doctor if..." instead).
# A doubt about a hospital-level sign still counts in full: being wrong there is too dangerous.
UNSURE_DIVISOR = 3


@dataclass(frozen=True)
class Injury:
    id: str
    name: str
    categories: tuple[str, ...]
    photo_family: str
    advice_group: str
    urgency: str
    child_urgency: str


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    seriousness: int  # points a yes (or not sure) adds; 0 = not a warning sign
    only_if: tuple[str, str] | None  # (question id, answer) that must have been given first
    because: str = ""  # shown on the result page when a yes / not sure made the advice more careful
    sign: str = ""  # the "see a doctor if..." line, e.g. "any part of it turns white" ("" = not listed)
    ask_in: tuple[str, ...] = ()  # only asked in these "what happened?" categories (empty = any)


@dataclass(frozen=True)
class Content:
    injuries: dict[str, Injury]
    questions: dict[str, Question]
    cells: dict[tuple[str, str], str]  # (injury id, question id) -> "y" / "s" / "n" / ""


@dataclass
class Check:
    """One person's check in progress."""

    child: bool
    scores: dict[str, float]
    answers: dict[str, str] = field(default_factory=dict)  # in the order they were given
    start_with: dict = field(default_factory=dict)  # start()'s arguments, so undo can replay everything
    points: int = 0  # seriousness points so far
    questions_asked: int = 0  # only the ones asked to tell injuries apart


@dataclass
class Result:
    best: Injury
    also: list[Injury]  # other plausible injuries that need different advice
    urgency: str
    matched: bool  # False = the answers don't fit anything we know
    child_careful: bool = False  # True = being a child made the advice more careful
    reasons: list[tuple[str, bool]] = field(default_factory=list)  # the "why we said this" lines
    raised: bool = False  # the advice is more urgent than the best match on its own, see raised_above()


# ---------- loading the tables ----------


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA_DIR / name).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


@cache
def load_content() -> Content:
    """Read the three tables once, and fail loudly on typos instead of giving wrong advice later."""
    injuries = {}
    for row in read_csv("injuries.csv"):
        for level in (row["urgency"], row["child_urgency"]):
            if level not in URGENCY_ORDER:
                raise ValueError(f"injuries.csv: {row['id']} has unknown urgency {level!r}")
        # why: a child must never get less careful advice than an adult
        if URGENCY_ORDER.index(row["child_urgency"]) < URGENCY_ORDER.index(row["urgency"]):
            raise ValueError(f"injuries.csv: {row['id']} child_urgency is lower than urgency")
        injuries[row["id"]] = Injury(
            row["id"], row["name"], tuple(row["categories"].split("|")),
            row["photo_family"], row["advice_group"], row["urgency"], row["child_urgency"],
        )

    questions = {}
    for row in read_csv("questions.csv"):
        if not row["seriousness"].isdigit():
            raise ValueError(f"questions.csv: {row['id']} seriousness must be a whole number, not {row['seriousness']!r}")
        only_if = tuple(row["only_if"].split("=")) if row["only_if"] else None
        if only_if and (len(only_if) != 2 or only_if[1] not in (YES, NO, NOT_SURE)):
            raise ValueError(f"questions.csv: {row['id']} only_if must look like question=yes, not {row['only_if']!r}")
        questions[row["id"]] = Question(
            row["id"], row["text"], int(row["seriousness"]), only_if,
            (row.get("because") or "").strip(), (row.get("sign") or "").strip(),
            tuple(c for c in (row.get("ask_in") or "").split("|") if c),
        )
    for question in questions.values():
        for column in ("text", "because", "sign"):
            check_placeholders(getattr(question, column), f"questions.csv: {question.id} {column}")
        if question.only_if and question.only_if[0] not in questions:
            raise ValueError(f"questions.csv: {question.id} depends on unknown question {question.only_if[0]!r}")

    cells = {}
    for row in read_csv("answers.csv"):
        if row["injury"] not in injuries:
            raise ValueError(f"answers.csv: unknown injury {row['injury']!r}")
        for question_id in questions:
            cell = row.get(question_id) or ""
            if cell not in CHANCE_OF_YES:
                raise ValueError(f"answers.csv: {row['injury']} / {question_id} has {cell!r}, use y, s, n or blank")
            cells[row["injury"], question_id] = cell
    return Content(injuries, questions, cells)


# ---------- small helpers ----------


def chance_of_yes(injury_id: str, question_id: str) -> float:
    return CHANCE_OF_YES[load_content().cells.get((injury_id, question_id), "")]


def points_for(question: Question, reply: str) -> int:
    """Seriousness points one reply adds: all of them for yes, see UNSURE_DIVISOR for not sure."""
    if reply == YES:
        return question.seriousness
    if reply == NOT_SURE:
        if question.seriousness >= POINTS_FOR["hospital_now"]:
            return question.seriousness
        return question.seriousness // UNSURE_DIVISOR
    return 0


def urgency_from_points(points: int) -> str:
    """Turn seriousness points into an urgency level."""
    level = "home"
    for candidate, needed in POINTS_FOR.items():
        if points >= needed:
            level = candidate
    return level


def higher(level_a: str, level_b: str) -> str:
    """The more urgent of two urgency levels."""
    return max(level_a, level_b, key=URGENCY_ORDER.index)


def shares(check: Check) -> dict[str, float]:
    """Each injury's share of the total score (they add up to 1)."""
    total = sum(check.scores.values())
    return {injury: score / total for injury, score in check.scores.items()}


def group_shares(weights: dict[str, float]) -> dict[str, float]:
    """Add up the weights per advice group, as shares that add up to 1."""
    injuries = load_content().injuries
    totals: dict[str, float] = {}
    for injury, weight in weights.items():
        group = injuries[injury].advice_group
        totals[group] = totals.get(group, 0.0) + weight
    total = sum(totals.values())
    return {group: weight / total for group, weight in totals.items()}


def entropy(distribution: dict[str, float]) -> float:
    """How unclear things are, in bits: 0 = one answer is certain, higher = more mixed up."""
    return -sum(p * math.log2(p) for p in distribution.values() if p > 0)


def contenders(check: Check) -> list[str]:
    top = max(check.scores.values())
    return [injury for injury, score in check.scores.items() if score >= top * CONTENDER_CUT]


def can_ask(question: Question, check: Check, still_in: list[str]) -> bool:
    """Not asked yet, its 'only if' is met, and it says something about at least one contender."""
    if question.id in check.answers:
        return False
    if question.only_if and not gate_open(question, check):
        return False
    # why: e.g. "Is their nose bleeding?" can tell a cut from an infection, but makes no sense after "I cut myself"
    if question.ask_in and check.start_with.get("category") not in question.ask_in:
        return False
    cells = load_content().cells
    return any(cells.get((injury, question.id), "") for injury in still_in)


def gate_open(question: Question, check: Check) -> bool:
    """True if the question's 'only if' answer was given.

    why: "not sure" opens every gate, so a doubt (e.g. "is it infected?") never hides a follow-up warning sign
    """
    parent, needed = question.only_if
    given = check.answers.get(parent)
    return given == needed or given == NOT_SURE


def waiting_parents(check: Check, still_in: list[str]) -> list[Question]:
    """Unanswered questions that a relevant warning sign depends on (ask these first, so it can be asked)."""
    data = load_content()
    parents = []
    for question in data.questions.values():
        if not (question.seriousness and question.only_if) or question.only_if[0] in check.answers:
            continue
        if not any(data.cells.get((injury, question.id), "") for injury in still_in):
            continue
        parent = data.questions[question.only_if[0]]
        if can_ask(parent, check, still_in) and parent not in parents:
            parents.append(parent)
    return parents


def information_gain(question: Question, check: Check, still_in: list[str]) -> float:
    """How much clearer the ADVICE is expected to get after this question (in bits).

    why: this is the 50%-split idea done properly. A question everyone answers "sometimes" also
    has a 50% yes-chance, but it tells us nothing; this measure correctly scores it near zero.
    """
    weights = {injury: check.scores[injury] for injury in still_in}
    total = sum(weights.values())
    p_yes = sum(w * chance_of_yes(i, question.id) for i, w in weights.items()) / total
    if_yes = {i: w * chance_of_yes(i, question.id) for i, w in weights.items()}
    if_no = {i: w * (1 - chance_of_yes(i, question.id)) for i, w in weights.items()}
    expected_after = p_yes * entropy(group_shares(if_yes)) + (1 - p_yes) * entropy(group_shares(if_no))
    return entropy(group_shares(weights)) - expected_after


# ---------- the three steps the app calls ----------


def start(
    category: str | None = None,
    child: bool = False,
    photo_scores: dict[str, float] | None = None,
    photo_sure: bool = False,
    known_injury: str | None = None,
    ruled_out: list[str] | None = None,
    given: dict[str, str] | None = None,
    ask_first: list[str] | None = None,
) -> Check:
    """Starting scores from what we already know."""
    injuries = load_content().injuries
    if known_injury:
        if known_injury not in injuries:
            raise ValueError(f"unknown injury {known_injury!r}")
        scores = {i: 1.0 if i == known_injury else KNOWN_OTHERS for i in injuries}
        # why: questions limited to a category (ask_in) need to know it, e.g. "bitten" for a dog bite
        category = category or injuries[known_injury].categories[0]
        start_with = {
            "child": child, "known_injury": known_injury, "category": category, "given": given, "ask_first": ask_first,
        }
        check = Check(child=child, scores=scores, start_with=start_with)
        for question_id, reply in (given or {}).items():
            answer(check, question_id, reply)
        check.questions_asked = 0
        return check

    scores = {}
    for injury in injuries.values():
        score = 1.0
        if category and category in injury.categories:
            score *= CATEGORY_BOOST
        if photo_scores and injury.photo_family:
            photo_score = min(max(photo_scores.get(injury.photo_family, 0.0), 0.0), 1.0)  # keep it within 0..1
            score *= 1 + photo_score * PHOTO_STRENGTH[photo_sure]
        # why: low, not zero, so a mistaken tap in the danger step can still be outvoted by later answers
        if ruled_out and injury.id in ruled_out:
            score *= RULED_OUT
        scores[injury.id] = score
    start_with = {
        "category": category, "child": child, "photo_scores": photo_scores, "photo_sure": photo_sure,
        "ruled_out": ruled_out, "given": given, "ask_first": ask_first,
    }
    check = Check(child=child, scores=rescaled(scores), start_with=start_with)
    # why: answers the category already implies (e.g. "Cut" means "yes, there's a cut") aren't asked again
    for question_id, reply in (given or {}).items():
        answer(check, question_id, reply)
    check.questions_asked = 0
    return check


def next_question(check: Check) -> Question | None:
    """The next question to ask, or None when we know enough."""
    questions = load_content().questions.values()
    still_in = contenders(check)

    # why: once warning signs say "hospital now", more questions can't change what they should do
    if urgency_from_points(check.points) == "hospital_now":
        return None

    # 0. warning signs their own words seemed to mention, so they confirm them before anything else
    for question_id in check.start_with.get("ask_first") or []:
        if question_id not in check.answers and question_id in load_content().questions:
            return load_content().questions[question_id]

    # 1. warning signs first (safety beats asking fewer questions)
    for question in questions:
        if question.seriousness and can_ask(question, check, still_in):
            return question
    # why: a warning sign blocked by an unanswered 'only if' question would otherwise never be asked
    if parents := waiting_parents(check, still_in):
        return parents[0]

    # 2. stop if the advice is clear enough, or we've asked enough
    if check.questions_asked >= MAX_QUESTIONS:
        return None
    if max(group_shares(check.scores).values()) >= STOP_SHARE:
        return None

    # 3. otherwise the question expected to clear things up the most (first one wins a tie)
    askable = [q for q in questions if can_ask(q, check, still_in)]
    if not askable:
        return None
    best = max(askable, key=lambda q: information_gain(q, check, still_in))
    return best if information_gain(best, check, still_in) >= MIN_GAIN else None


def answer(check: Check, question_id: str, reply: str) -> None:
    """Record a reply (yes / no / not_sure) and update the scores and urgency."""
    if reply not in (YES, NO, NOT_SURE):
        raise ValueError(f"reply must be yes, no or not_sure, not {reply!r}")
    question = load_content().questions[question_id]
    if question_id in check.answers:
        return  # why: a double-tap or page refresh must not count the same answer twice
    check.answers[question_id] = reply
    if not question.seriousness:
        check.questions_asked += 1

    check.points += points_for(question, reply)

    if reply == NOT_SURE:
        return
    for injury in check.scores:
        p = chance_of_yes(injury, question_id)
        check.scores[injury] *= p if reply == YES else 1 - p
    check.scores = rescaled(check.scores)


def result(check: Check) -> Result:
    """The advice to give: best match, other possibilities, and how urgent it is."""
    injuries = load_content().injuries
    share = shares(check)
    best_group = max(group_shares(check.scores).items(), key=lambda item: item[1])[0]
    best = max((i for i in share if injuries[i].advice_group == best_group), key=share.get)

    # why: the best match always counts, even when its group is split into many small shares
    plausible = {best} | {i for i, s in share.items() if s >= PLAUSIBLE_SHARE}
    also = []
    for injury in sorted(plausible, key=share.get, reverse=True):
        group = injuries[injury].advice_group
        if group != best_group and group not in {a.advice_group for a in also}:
            also.append(injuries[injury])

    matched = contradictions(check, best) < NO_MATCH_AFTER
    # why: work out the advice for an adult AND as given, so we can tell whether age changed it
    adult_urgency = final_urgency(check, plausible, matched, child=False)
    urgency = final_urgency(check, plausible, matched, child=check.child)
    child_careful = URGENCY_ORDER.index(urgency) > URGENCY_ORDER.index(adult_urgency)
    # why: under "home care" the warning-sign lines would read like a contradiction, so leave them out
    why = reasons(check) if urgency != "home" else []
    return Result(
        best=injuries[best], also=also, urgency=urgency, matched=matched, child_careful=child_careful, reasons=why,
        raised=raised_above(check, injuries[best], urgency),
    )


def raised_above(check: Check, best: Injury, urgency: str) -> bool:
    """True if the advice is more urgent than the best match alone (a worse injury is possible, or signs added up).

    why: the page then shows the best match's steps as "do this until you get help" and hides its
    reassuring note ("heals in 2 weeks"), instead of borrowing steps from an injury they may not have.
    """
    own = best.child_urgency if check.child else best.urgency
    return URGENCY_ORDER.index(urgency) > URGENCY_ORDER.index(own)

def final_urgency(check: Check, plausible: set[str], matched: bool, child: bool) -> str:
    """Worst plausible case, raised by warning-sign points, skipped warning signs and unmatched answers."""
    injuries = load_content().injuries
    # why: worst plausible case. 20% snake bite must never be outvoted by 80% insect bite
    urgency = urgency_from_points(check.points)
    for injury in plausible:
        urgency = higher(urgency, injuries[injury].child_urgency if child else injuries[injury].urgency)
    # why: if they skipped before we asked about warning signs, we can't say "home care" safely
    if warning_signs_left(check) or not matched:
        urgency = higher(urgency, "doctor_today")
    return urgency


def reasons(check: Check) -> list[tuple[str, bool]]:
    """The "because you said..." lines: (text, they were unsure) for each warning sign that counted.

    why: only warning signs that added points are listed, in the order they were answered, so the
    list explains the urgency without repeating every answer back at them.
    """
    questions = load_content().questions
    lines = []
    # why: all answers, not just tapped ones, so a warning sign read from their own words is explained too
    for question_id, reply in check.answers.items():
        question = questions[question_id]
        if question.because and points_for(question, reply):
            lines.append((question.because, reply == NOT_SURE))
    return lines


def unsure_signs(check: Check) -> list[Question]:
    """Warning signs they tapped "not sure" on that only counted in part (see UNSURE_DIVISOR).

    why: the result page lists these, so a doubt that didn't change the advice still gets seen and checked
    """
    questions = load_content().questions
    unsure = [questions[question_id] for question_id, reply in check.answers.items() if reply == NOT_SURE]
    # why: only signs that would mean "see a doctor" on their own, so the box never overstates a 1-point sign
    doctor = POINTS_FOR["doctor_today"]
    return [q for q in unsure if q.seriousness >= doctor and points_for(q, NOT_SURE) < q.seriousness]


def warning_signs_left(check: Check) -> bool:
    """True if a warning sign that applies to the current contenders hasn't been asked yet."""
    still_in = contenders(check)
    askable = any(q.seriousness and can_ask(q, check, still_in) for q in load_content().questions.values())
    return askable or bool(waiting_parents(check, still_in))


def user_answers(check: Check) -> list[str]:
    """The questions the user actually answered, in order (not the ones their category implied)."""
    given = check.start_with.get("given") or {}
    return [question_id for question_id in check.answers if question_id not in given]


def undo(check: Check) -> Check:
    """Take back the last answer: start again with the same information and replay all but the last."""
    replayed = start(**check.start_with)
    for question_id in user_answers(check)[:-1]:
        answer(replayed, question_id, check.answers[question_id])
    return replayed


def most_likely(check: Check, limit: int = 5) -> list[tuple[Injury, float]]:
    """The likeliest injuries right now with their chance, for "show me what it could be"."""
    injuries = load_content().injuries
    share = shares(check)
    ranked = sorted(share, key=share.get, reverse=True)[:limit]
    return [(injuries[i], share[i]) for i in ranked if share[i] >= PLAUSIBLE_SHARE / 2]


def progress(check: Check) -> str:
    """A rough feeling of how far along we are: "nearly_done" or "a_few_more" (no exact numbers)."""
    clear_enough = max(group_shares(check.scores).values()) >= (STOP_SHARE + 0.5) / 2
    return "nearly_done" if clear_enough or check.questions_asked >= MAX_QUESTIONS - 2 else "a_few_more"


def contradictions(check: Check, injury_id: str) -> int:
    """Answers that clearly go against this injury (yes where it says 'no', no where it says 'yes')."""
    cells = load_content().cells
    count = 0
    for question_id, reply in check.answers.items():
        cell = cells.get((injury_id, question_id), "")
        count += (reply == YES and cell == "n") or (reply == NO and cell == "y")
    return count


def rescaled(scores: dict[str, float]) -> dict[str, float]:
    """Divide by the top score so numbers never shrink toward zero after many answers."""
    top = max(scores.values())
    return {injury: score / top for injury, score in scores.items()}
