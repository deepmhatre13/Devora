from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class TokenCryptoError(ValueError):
    """Raised when token encryption/decryption fails or key is missing/invalid."""


class TokenCrypto:
    """Authenticated Fernet encryption for per-user OAuth access tokens."""

    def __init__(self, key: str | None):
        if not key or not key.strip():
            raise TokenCryptoError("GITHUB_TOKEN_ENCRYPTION_KEY is required")
        try:
            self._fernet = Fernet(key.strip().encode("utf-8"))
        except Exception as exc:
            raise TokenCryptoError(f"Invalid GITHUB_TOKEN_ENCRYPTION_KEY: {exc}") from exc

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            raise TokenCryptoError("Cannot encrypt empty token")
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            raise TokenCryptoError("Cannot decrypt empty ciphertext")
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise TokenCryptoError("Token decryption failed: invalid or tampered ciphertext") from exc
