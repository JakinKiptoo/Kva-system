# voting/templatetags/voting_extras.py
from django import template

register = template.Library()


@register.filter
def dict_get(d, key):
    """
    Usage: {{ my_dict|dict_get:key }}
    Safely retrieves a value from a dict by key in a Django template.
    Returns None if the key is absent.
    """
    try:
        return d.get(key)
    except (AttributeError, TypeError):
        return None