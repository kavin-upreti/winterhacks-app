from django import template

from triage.wording import person as fill_person

register = template.Library()


@register.filter
def person(text: str, you) -> str:
    """{{ question.text|person:you }} -> "your" / "their" wording, and the part they named (see triage/wording.py)."""
    # why: `you` is a Speaker from the context processor; a plain bool (e.g. in tests) still works
    return fill_person(text or "", you)
