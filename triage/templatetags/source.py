from urllib.parse import urlparse

from django import template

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
