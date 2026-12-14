"""Phone helpers for Google Contacts integration."""
import re


def primary_phone(person):
    """Return the best phone number string from a People API person resource."""
    phones = person.get("phoneNumbers") or []
    if not phones:
        return None
    preferred = None
    for p in phones:
        value = (p.get("value") or "").strip()
        if not value:
            continue
        ptype = (p.get("type") or "").lower()
        if ptype in ("mobile", "cell", "iphone"):
            return value
        if preferred is None:
            preferred = value
    return preferred


def format_tel_href(raw):
    """Normalize a phone string for a tel: URI (prefer E.164 for IL numbers)."""
    if not raw:
        return None
    cleaned = re.sub(r"[^\d+]", "", str(raw))
    if not cleaned:
        return None
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    elif cleaned.startswith("0") and len(cleaned) >= 9:
        cleaned = "+972" + cleaned[1:]
    return cleaned
