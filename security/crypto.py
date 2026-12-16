"""Symmetric encryption helpers built on cryptography.fernet (Docs/02 §4, checklist 03).

All agent-owned ciphertext (settings secrets and cloud payloads) goes through this
module. Errors never include the plaintext, ciphertext, or secret key.
"""
import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

import config

# Non-secret domain separator for PBKDF2; the key string itself is the secret.
_SALT = b"dentellix-agent-v1"
_ITERATIONS = 100_000


class EncryptionError(Exception):
    """Raised when a value cannot be encrypted."""


class DecryptionError(Exception):
    """Raised when ciphertext is malformed, tampered with, or decrypted with the wrong key."""


def _fernet(key: str) -> Fernet:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=_SALT, iterations=_ITERATIONS)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(key.encode())))


def encrypt(plaintext: str, key: str | None = None) -> str:
    """Encrypt ``plaintext`` with the configured (or provided) key."""
    if not isinstance(plaintext, str) or not plaintext:
        raise EncryptionError("plaintext must be a non-empty string")
    secret = key or config.ENCRYPTION_KEY
    if not secret:
        raise EncryptionError("encryption key is not configured")
    try:
        return _fernet(secret).encrypt(plaintext.encode()).decode()
    except Exception as exc:
        raise EncryptionError("failed to encrypt value") from exc


def decrypt(ciphertext: str, key: str | None = None) -> str:
    """Decrypt ``ciphertext``; raises DecryptionError on any invalid input."""
    if not isinstance(ciphertext, str) or not ciphertext:
        raise DecryptionError("ciphertext must be a non-empty string")
    secret = key or config.ENCRYPTION_KEY
    if not secret:
        raise DecryptionError("encryption key is not configured")
    try:
        return _fernet(secret).decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise DecryptionError("failed to decrypt value") from exc
    except Exception as exc:
        raise DecryptionError("failed to decrypt value") from exc

