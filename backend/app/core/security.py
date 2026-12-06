import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import settings

ALGORITHM = "HS256"
PASSWORD_RULE = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,64}$")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


# Verified against when the account does not exist, so response time does not reveal which emails are registered.
_DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def is_strong_password(password: str) -> bool:
    return bool(PASSWORD_RULE.match(password))


def create_access_token(user_id: int, role: str, version: int = 0) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {"sub": str(user_id), "role": role, "ver": version, "iat": datetime.now(timezone.utc),
               "exp": expires}
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM], options={"require": ["exp", "sub", "role"]})


def generate_otp() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_otp(mobile: str, code: str) -> str:
    return hmac.new(settings.secret_key.encode(), f"{mobile}:{code}".encode(), hashlib.sha256).hexdigest()
