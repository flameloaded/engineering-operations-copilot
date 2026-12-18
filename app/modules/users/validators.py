import re

from app.core.exceptions import BadRequestError
from app.shared.constants import USER_EMAIL_MAX_LENGTH


def normalize_email(value: str) -> str:
    """Deliberately limited to ordinary ASCII mailbox identifiers."""
    email = value.strip().lower()
    local, sep, domain = email.rpartition("@")
    if (
        not sep
        or len(email) > USER_EMAIL_MAX_LENGTH
        or not 1 <= len(local) <= 64
        or not re.fullmatch(r"[a-z0-9!#$%&'*+/=?^_`{|}~.-]+", local)
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain
        )
    ):
        raise BadRequestError(
            "A valid email address is required.", code="INVALID_EMAIL"
        )
    return email
