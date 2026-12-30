"""Password hashing for store accounts: scrypt with a random salt per password.

Only the hash is stored. The text form keeps its own parameters, so they can be raised later
without breaking the hashes already stored.
"""

import base64
import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 1
# Compared against when no such account exists, so an unknown name takes as long as a known one.
NOBODY = "$".join(
    ("scrypt", str(N), str(R), str(P))
    + tuple(base64.b64encode(bytes(size)).decode() for size in (16, 32))
)


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = _derive(password, salt, N, R, P)
    encoded = (base64.b64encode(part).decode() for part in (salt, derived))
    return "$".join(("scrypt", str(N), str(R), str(P), *encoded))


def password_matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, derived = stored.split("$")
    actual = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, base64.b64decode(derived))
