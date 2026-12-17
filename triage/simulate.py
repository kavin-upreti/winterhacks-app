"""Play hundreds of pretend users through the engine and report how well it does.

Run:  python -m triage.simulate
Each pretend user has a real injury and answers the questions the way the table says such a person
usually would (so sometimes "wrongly"), and sometimes taps "not sure".
"""

import random

from triage import engine

USERS_PER_INJURY = 300
NOT_SURE_RATE = 0.15  # how often a pretend user taps "not sure"
SEED = 0


def pretend_answer(rng: random.Random, injury_id: str, question_id: str) -> tuple[str, str]:
    """(what's really true, what the user taps)."""
    truth = engine.YES if rng.random() < engine.chance_of_yes(injury_id, question_id) else engine.NO
    tapped = engine.NOT_SURE if rng.random() < NOT_SURE_RATE else truth
    return truth, tapped


def run_one(rng: random.Random, injury: engine.Injury) -> dict:
    """One pretend user from start to result."""
    child = rng.random() < 0.3
    check = engine.start(category=rng.choice(injury.categories), child=child)
    true_points = 0
    while (question := engine.next_question(check)) is not None:
        truth, tapped = pretend_answer(rng, injury.id, question.id)
        true_points += question.seriousness if truth == engine.YES else 0
        engine.answer(check, question.id, tapped)
    true_urgency = engine.higher(injury.child_urgency if child else injury.urgency, engine.urgency_from_points(true_points))
    found = engine.result(check)
    rank = engine.URGENCY_ORDER.index
    return {
        "right_advice": found.best.advice_group == injury.advice_group,
        "questions": len(check.answers),
        "too_relaxed": rank(found.urgency) < rank(true_urgency),
        "too_careful": rank(found.urgency) > rank(true_urgency),
    }


def main() -> None:
    rng = random.Random(SEED)
    everyone = []
    print(f"{'injury':16s} right advice  questions  too relaxed  too careful")
    for injury in engine.load_content().injuries.values():
        runs = [run_one(rng, injury) for _ in range(USERS_PER_INJURY)]
        everyone += runs
        print(
            f"{injury.id:16s} {sum(r['right_advice'] for r in runs) / len(runs):11.0%}"
            f"  {sum(r['questions'] for r in runs) / len(runs):9.1f}"
            f"  {sum(r['too_relaxed'] for r in runs) / len(runs):11.0%}"
            f"  {sum(r['too_careful'] for r in runs) / len(runs):11.0%}"
        )
    n = len(everyone)
    print(
        f"\nOVERALL: right advice {sum(r['right_advice'] for r in everyone) / n:.0%}, "
        f"{sum(r['questions'] for r in everyone) / n:.1f} questions on average, "
        f"too relaxed {sum(r['too_relaxed'] for r in everyone) / n:.1%} (the dangerous one), "
        f"too careful {sum(r['too_careful'] for r in everyone) / n:.0%}"
    )


if __name__ == "__main__":
    main()
