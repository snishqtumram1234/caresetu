"""Chunk 18: the QR share link's token and PIN.

The token is random and long (unguessable). The PIN is 4 random digits, shown
once to the reviewer and stored only as a salted PBKDF2 hash. Every 5th wrong
PIN locks the link for 15 minutes; 20 wrong PINs disable it until a reviewer
makes a new link (a guesser gets 20 of 10,000 tries: 0.2%).
"""

import hashlib
import hmac
import secrets
from datetime import timedelta

LOCK_EVERY = 5
LOCK_FOR = timedelta(minutes=15)
MAX_FAILED = 20
ROUNDS = 200_000


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_pin() -> str:
    return f"{secrets.randbelow(10_000):04d}"


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ROUNDS)
    return f"pbkdf2_sha256${ROUNDS}${salt.hex()}${digest.hex()}"


def check_pin(pin: str, stored: str) -> bool:
    _, rounds, salt, digest = stored.split("$")
    got = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(rounds))
    return hmac.compare_digest(got.hex(), digest)
