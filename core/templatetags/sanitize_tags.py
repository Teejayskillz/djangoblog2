from django import template
from django.utils.safestring import mark_safe
import re

register = template.Library()

@register.filter(name='strip_template_tags')
def strip_template_tags(value):
    """
    Remove occurrences of Django template variable/tag markers like {{ ... }} and {% ... %}
    from strings stored in the database so they don't appear raw in rendered pages.
    """
    if not value:
        return value
    s = str(value)
    # Remove {{ ... }} and {% ... %} occurrences
    s = re.sub(r"\{\{.*?\}\}", "", s)
    s = re.sub(r"\{\%.*?\%\}", "", s)
    return s.strip()


@register.filter(name='lazy_load_images')
def lazy_load_images(value):
    """Add native lazy loading to article images unless the author chose otherwise."""
    if not value:
        return value

    def add_attributes(match):
        image_tag = match.group(0)
        if not re.search(r'\bloading\s*=', image_tag, re.IGNORECASE):
            image_tag = image_tag[:-1] + ' loading="lazy">'
        if not re.search(r'\bdecoding\s*=', image_tag, re.IGNORECASE):
            image_tag = image_tag[:-1] + ' decoding="async">'
        return image_tag

    return mark_safe(re.sub(r'<img\b[^>]*>', add_attributes, str(value), flags=re.IGNORECASE))