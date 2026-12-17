"""Play the akinator in the terminal, to test how it feels.

Run:  python -m triage.play
Answer with y (yes), n (no) or ? (not sure), or s to skip straight to the advice.
"""

from triage import engine

REPLIES = {"y": engine.YES, "n": engine.NO, "?": engine.NOT_SURE}


def ask(prompt: str, allowed: set[str]) -> str:
    """Keep asking until the reply is one of the allowed ones."""
    while True:
        try:
            reply = input(prompt).strip().lower()
        except EOFError:
            raise SystemExit(0) from None
        if reply in allowed:
            return reply
        print(f"  please type one of: {', '.join(sorted(allowed))}")


def show_leaders(check: engine.Check) -> None:
    """Peek at the top 3 injuries, so we can see the engine thinking."""
    share = engine.shares(check)
    top = sorted(share, key=share.get, reverse=True)[:3]
    print("     (" + ", ".join(f"{i} {share[i]:.0%}" for i in top) + f" | seriousness points: {check.points})")


def main() -> None:
    categories = sorted({c for i in engine.load_content().injuries.values() for c in i.categories})
    category = ask(f"What happened? {categories}: ", set(categories))
    child = ask("Is it a child? (y/n): ", {"y", "n"}) == "y"
    check = engine.start(category=category, child=child)

    while (question := engine.next_question(check)) is not None:
        show_leaders(check)
        reply = ask(f"{question.text} (y/n/?/s): ", set(REPLIES) | {"s"})
        if reply == "s":
            break  # why: people can jump to the advice any time; the result is still safe at every point
        engine.answer(check, question.id, REPLIES[reply])

    found = engine.result(check)
    print(f"\nAdvice for: {found.best.name}   urgency: {found.urgency}")
    if found.also:
        print("Could also be: " + ", ".join(injury.name for injury in found.also))
    if not found.matched:
        print("Your answers don't match anything we know well: see a doctor.")


if __name__ == "__main__":
    main()
