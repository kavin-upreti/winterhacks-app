from django import template

from triage.wording import person as fill_person

register = template.Library()


@register.filter
def person(text: str, you: bool) -> str:
    """{{ question.text|person:you }} -> "your" / "their" wording (see triage/wording.py)."""
    return fill_person(text or "", bool(you))
