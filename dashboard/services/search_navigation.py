"""Bounded URL handoff for global catalog search, without any data reads."""
from urllib.parse import parse_qs, urlencode

MAX_QUERY = 160


def search_href(query):
    if not isinstance(query, str):
        return None
    query = query.strip()
    if not query or len(query) > MAX_QUERY:
        return None
    return '/?' + urlencode({'q': query})


def query_from_url(search):
    if not isinstance(search, str) or len(search) > 2500:
        return ''
    try:
        values = parse_qs(search.lstrip('?'), max_num_fields=16).get('q', [])
    except ValueError:
        return ''
    if len(values) != 1 or len(values[0]) > MAX_QUERY:
        return ''
    return values[0].strip()


def tab_from_url(search):
    """Optional workspace tab (``?tab=impact``). Only a short slug is returned; validation is up to the caller."""
    if not isinstance(search, str) or len(search) > 2500:
        return None
    try:
        values = parse_qs(search.lstrip('?'), max_num_fields=16).get('tab', [])
    except ValueError:
        return None
    if len(values) != 1:
        return None
    value = values[0].strip().lower()
    return value if 0 < len(value) <= 32 and value.replace('-', '').isalnum() else None
