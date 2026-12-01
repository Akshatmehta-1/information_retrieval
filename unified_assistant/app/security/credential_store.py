"""Secure local credential storage using Windows Credential Manager / DPAPI."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Protocol

import keyring

logger = logging.getLogger("unified_assistant.security")


class SecretBackend(Protocol):
    """Protocol for secret storage backends."""

    def set_password(self, service: str, username: str, password: str) -> None: ...
    def get_password(self, service: str, username: str) -> str | None: ...
    def delete_password(self, service: str, username: str) -> None: ...


class InMemorySecretBackend:
    """Isolated in-memory backend for unit tests."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


def dpapi_protect(plaintext: str) -> str:
    """Protect a string with Windows DPAPI if available; otherwise return UTF-8 base64."""
    raw = plaintext.encode("utf-8")
    try:
        import win32crypt  # type: ignore

        encrypted = win32crypt.CryptProtectData(raw, "UnifiedAssistant", None, None, None, 0)
        return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        return "b64:" + base64.b64encode(raw).decode("ascii")


def dpapi_unprotect(encoded: str) -> str:
    """Unprotect a DPAPI-protected string."""
    if encoded.startswith("dpapi:"):
        import win32crypt  # type: ignore

        blob = base64.b64decode(encoded[len("dpapi:") :])
        _, raw = win32crypt.CryptUnprotectData(blob, None, None, None, 0)
        return raw.decode("utf-8")
    if encoded.startswith("b64:"):
        return base64.b64decode(encoded[len("b64:") :]).decode("utf-8")
    return encoded


class CredentialStore:
    """Stores and retrieves OAuth tokens and secrets without writing plaintext to SQLite."""

    def __init__(
        self,
        service_name: str = "UnifiedInformationRetrievalAssistant",
        backend: SecretBackend | None = None,
        fallback_dir: Path | None = None,
    ) -> None:
        self.service_name = service_name
        self._backend = backend or keyring
        self._fallback_dir = fallback_dir

    def _fallback_file(self, key: str) -> Path | None:
        if self._fallback_dir is None:
            return None
        safe_key = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
        return self._fallback_dir / f"{safe_key}.dpapi"

    def save_secret(self, key: str, value: str) -> str:
        """Save secret securely and return a non-secret reference identifier."""
        protected = dpapi_protect(value)
        try:
            self._backend.set_password(self.service_name, key, protected)
            return f"keyring://{self.service_name}/{key}"
        except Exception as exc:
            fb = self._fallback_file(key)
            if fb is None:
                raise
            logger.info("Keyring unavailable/size-limited (%s); using DPAPI file store.", exc)
            fb.parent.mkdir(parents=True, exist_ok=True)
            fb.write_text(protected, encoding="utf-8")
            return f"dpapi://{fb.name}"

    def get_secret(self, key: str) -> str | None:
        """Retrieve and unprotect a stored secret."""
        try:
            stored = self._backend.get_password(self.service_name, key)
            if stored:
                return dpapi_unprotect(stored)
        except Exception as exc:
            logger.debug("Keyring read error for %s: %s", key, exc)

        fb = self._fallback_file(key)
        if fb is not None and fb.exists():
            return dpapi_unprotect(fb.read_text(encoding="utf-8").strip())
        return None

    def delete_secret(self, key: str) -> None:
        """Remove a stored secret if it exists."""
        try:
            self._backend.delete_password(self.service_name, key)
        except Exception as exc:
            logger.debug("Ignoring delete_secret error for %s: %s", key, exc)
        fb = self._fallback_file(key)
        if fb is not None and fb.exists():
            fb.unlink(missing_ok=True)
