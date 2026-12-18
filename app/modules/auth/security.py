import hashlib
import hmac
import secrets
from datetime import UTC, datetime

from app.core.exceptions import BadRequestError
from app.shared.constants import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    SCRYPT_MAX_MEMORY,
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    TOKEN_BYTES,
)


def now() -> datetime:
    return datetime.now(UTC)


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_password(password: str) -> str:
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise BadRequestError(
            f"Password must contain {PASSWORD_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} characters."
        )
    salt = secrets.token_bytes(16)
    return "scrypt$v1$" + salt.hex() + "$" + _derive(password, salt).hex()


def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAX_MEMORY,
        dklen=32,
    )


def verify_password(password: str, stored: str | None) -> bool:
    if len(password) > PASSWORD_MAX_LENGTH:
        return False
    try:
        algorithm, version, salt_hex, key_hex = (
            stored or "scrypt$v1$" + "00" * 16 + "$" + "00" * 32
        ).split("$")
        salt, key = bytes.fromhex(salt_hex), bytes.fromhex(key_hex)
        if (
            algorithm != "scrypt"
            or version != "v1"
            or len(salt) != 16
            or len(key) != 32
        ):
            return False
        matched = hmac.compare_digest(_derive(password, salt), key)
        return matched and stored is not None
    except ValueError:
        return False
