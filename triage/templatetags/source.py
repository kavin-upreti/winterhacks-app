from pathlib import Path
from urllib.parse import urlparse

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.filter
def site_name(url: str) -> str:
    """'https://www.nhs.uk/conditions/burns/' -> 'nhs.uk', so a source reads as a name, not a long link."""
    host = urlparse(url or "").netloc
    return host.removeprefix("www.") or url


@register.filter
def get_item(mapping: dict, key: str):
    """{{ topics|get_item:myth.topic }}: look up a dict by a variable key in a template."""
    return mapping.get(key, "")


@register.simple_tag
def fresh(path: str) -> str:
    """{% fresh 'triage/patti.css' %}: the static URL plus ?v=<last change>, so phones never keep an old copy.

    why: a phone kept yesterday's stylesheet and drew the new pictures as black shapes
    """
    found = finders.find(path)
    try:
        version = int(Path(found).stat().st_mtime) if found else 0
    except OSError:
        version = 0  # why: a missing file must not break every page; the plain URL still works
    return f"{static(path)}?v={version}"
