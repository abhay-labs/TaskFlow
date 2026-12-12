from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Any, Optional
import uuid
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from jose import JWTError, jwt
from app.core.config import get_settings

password_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    return password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return password_hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def _resolve_verification_secret(kid: str) -> str:
    settings = get_settings()
    if kid == settings.JWT_KEY_ID:
        return settings.JWT_SECRET_KEY
    now = datetime.now(timezone.utc)
    for prev in settings.parsed_previous_jwt_keys():
        if prev.kid == kid:
            if prev.expires_at is not None and prev.expires_at <= now:
                raise JWTError("JWT signing key is retired")
            return prev.secret
    raise JWTError("Unknown JWT signing key id")


def encode_jwt_with_active_key(payload: dict[str, Any]) -> str:
    settings = get_settings()
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
        headers={"kid": settings.JWT_KEY_ID},
    )


def decode_jwt_with_keyring(token: str) -> dict[str, Any]:
    settings = get_settings()
    header = jwt.get_unverified_header(token)
    if header.get("alg") != settings.JWT_ALGORITHM:
        raise JWTError("Unsupported JWT algorithm")
    kid = str(header.get("kid") or "").strip()
    if not kid:
        raise JWTError("Missing JWT key id")
    secret = _resolve_verification_secret(kid)
    return jwt.decode(
        token,
        secret,
        algorithms=[settings.JWT_ALGORITHM],
        audience=settings.JWT_AUDIENCE,
        issuer=settings.JWT_ISSUER,
    )


def create_access_token(
    subject: str,
    extra_claims: Optional[dict[str, Any]] = None,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, str, datetime]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": subject,
        "jti": jti,
        "type": "access",
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    encoded = encode_jwt_with_active_key(payload)
    return encoded, jti, expire


def decode_access_token(token: str) -> dict[str, Any]:
    payload = decode_jwt_with_keyring(token)
    if payload.get("type") != "access" or not payload.get("sub"):
        raise JWTError("Invalid access token claims")
    return payload
