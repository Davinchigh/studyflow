"""Optional sign-in. Neon Auth (Managed Better Auth) issues short-lived EdDSA JWTs; the API verifies
them against the branch's public keys. Signing in is never required: unsaved plans keep working by
workspace id alone, but a plan saved to an account only opens for that account.
"""
import os
from urllib.parse import urlparse

import jwt

NEON_AUTH_URL = os.getenv("NEON_AUTH_URL", "").strip().rstrip("/")
_jwks = jwt.PyJWKClient(f"{NEON_AUTH_URL}/.well-known/jwks.json", cache_keys=True, lifespan=3600) if NEON_AUTH_URL else None
_origin = "{0.scheme}://{0.netloc}".format(urlparse(NEON_AUTH_URL)) if NEON_AUTH_URL else ""


class InvalidToken(Exception):
    """The Authorization header is present but the token cannot be trusted."""


def enabled() -> bool:
    """True when NEON_AUTH_URL is set, so the API can check sign-in tokens."""
    return _jwks is not None


def user_from_header(header: str):
    """The signed-in user's id from an `Authorization: Bearer` header, None without one."""
    if not header:
        return None
    if not header.startswith("Bearer ") or _jwks is None:
        raise InvalidToken("Unsupported authorization header")
    token = header[len("Bearer "):].strip()
    try:
        key = _jwks.get_signing_key_from_jwt(token)
        # Neon Auth sets both issuer and audience to the Auth origin.
        # Leeway absorbs small clock differences: a freshly issued token can look "not yet valid".
        claims = jwt.decode(token, key.key, algorithms=["EdDSA"], issuer=_origin, audience=_origin,
                            leeway=60, options={"require": ["exp", "sub", "iss"]})
    except jwt.PyJWTError as error:
        raise InvalidToken(str(error)) from error
    return str(claims["sub"])
