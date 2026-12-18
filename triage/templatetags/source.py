from urllib.parse import urlparse

from django import template

register = template.Library()


@register.filter
def site_name(url: str) -> str:
    """'https://www.nhs.uk/conditions/burns/' -> 'nhs.uk', so a source reads as a name, not a long link."""
    host = urlparse(url or "").netloc
    return host.removeprefix("www.") or url
