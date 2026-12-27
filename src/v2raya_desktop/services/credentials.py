"""Secure session-token storage using the system keyring.

Only the JWT session token is stored; the username and password are never
persisted.  If no usable keyring is available, the token is kept in memory for
the current run only — there is deliberately no plain-text fallback file.
"""
from __future__ import annotations

import hashlib

from .. import APP_ID
from ..backend.client import normalize_backend_url

SERVICE_NAME = f"{APP_ID}-session"


class CredentialStore:
    def __init__(self) -> None:
        self._keyring = None
        self._available = False
        self._checked = False
        self._last_error = ""
        self._detect()

    def _detect(self) -> None:
        self._checked = True
        try:
            import keyring  # type: ignore
            from keyring.backends import fail  # type: ignore
        except Exception as exc:  # pragma: no cover - depends on environment
            self._available = False
            self._last_error = f"keyring is not installed ({type(exc).__name__})"
            return
        try:
            backend = keyring.get_keyring()
            if isinstance(backend, fail.Keyring):
                self._available = False
                self._last_error = "no usable keyring backend"
                return
            priority = getattr(backend, "priority", 0)
            if isinstance(priority, (int, float)) and priority <= 0:
                self._available = False
                self._last_error = "keyring backend has no priority"
                return
            self._keyring = keyring
            self._available = True
        except Exception as exc:  # pragma: no cover
            self._available = False
            self._last_error = f"keyring unavailable ({type(exc).__name__})"

    @property
    def available(self) -> bool:
        return self._available

    @property
    def backend_description(self) -> str:
        if not self._available:
            return "Unavailable (session kept in memory only)"
        try:
            backend = self._keyring.get_keyring()
            name = type(backend).__name__
            return f"System keyring ({name})"
        except Exception:
            return "System keyring"

    @staticmethod
    def _account(base_url: str) -> str:
        normalized = normalize_backend_url(base_url)
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
        return f"session:{digest}"

    def load(self, base_url: str) -> str | None:
        if not self._available or self._keyring is None:
            return None
        try:
            token = self._keyring.get_password(SERVICE_NAME, self._account(base_url))
            return token.strip() if token else None
        except Exception:
            return None

    def save(self, base_url: str, token: str) -> bool:
        if not token:
            return False
        if not self._available or self._keyring is None:
            return False
        try:
            self._keyring.set_password(SERVICE_NAME, self._account(base_url), token)
            return True
        except Exception as exc:  # pragma: no cover - depends on keyring state
            self._available = False
            self._last_error = f"keyring write failed ({type(exc).__name__})"
            return False

    def delete(self, base_url: str) -> None:
        if not self._available or self._keyring is None:
            return
        try:
            self._keyring.delete_password(SERVICE_NAME, self._account(base_url))
        except Exception:
            # Nothing stored, keyring locked, or backend changed: nothing to do.
            return

    def has_token(self, base_url: str) -> bool:
        return bool(self.load(base_url))
