import re

_BULBUL_PATTERN = re.compile(r"bulbul(?:\s*[_:.]?\s*v?\d+(?:\.\d+)?)?", re.IGNORECASE)


def sanitize_user_message(message: str) -> str:
    """Remove vendor model names from text returned to the website UI."""
    if not message:
        return message
    cleaned = _BULBUL_PATTERN.sub("", str(message))
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    return cleaned.strip()
