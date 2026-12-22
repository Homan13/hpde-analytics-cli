"""
Credential Manager Module

Securely stores and retrieves OAuth credentials using the system keyring.
Falls back to environment variables/.env file if keyring is unavailable.
"""

import logging
import os
from dataclasses import dataclass
from typing import Optional, Tuple

# Application identifier for keyring storage
APP_NAME = "hpde-analytics-cli"

# Credential keys
KEY_CONSUMER_KEY = "msr_consumer_key"
KEY_CONSUMER_SECRET = "msr_consumer_secret"  # noqa: S105 - keyring entry name, not a secret

# Try to import keyring, but don't fail if unavailable
try:
    import keyring

    KEYRING_AVAILABLE = True
except ImportError:
    KEYRING_AVAILABLE = False

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CredentialStatus:
    """Where consumer credentials can come from, and which source is in use."""

    keyring_available: bool
    in_keyring: bool
    in_environment: bool

    @property
    def active_source(self) -> Optional[str]:
        """``"keyring"``, ``"environment"``, or None when no credentials are configured."""
        if self.in_keyring:
            return "keyring"
        if self.in_environment:
            return "environment"
        return None


class CredentialManager:
    """
    Manages OAuth credentials with secure storage.

    Priority order for credential retrieval:
    1. System keyring (if available and credentials stored)
    2. Environment variables
    3. Error; the CLI's --configure and the GUI's setup store them in the keyring
    """

    def __init__(self, app_name: str = APP_NAME):
        """
        Initialize the credential manager.

        Args:
            app_name: Application identifier for keyring storage
        """
        self.app_name = app_name

    def keyring_available(self) -> bool:
        """Check if keyring is available and functional."""
        if not KEYRING_AVAILABLE:
            return False

        # Test if keyring backend is actually working
        try:
            # Try to get a non-existent key to test functionality
            keyring.get_password(self.app_name, "__test__")
            return True
        except Exception:
            return False

    def get_credentials_from_keyring(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Retrieve credentials from system keyring.

        Returns:
            Tuple of (consumer_key, consumer_secret) or (None, None) if not found
        """
        if not self.keyring_available():
            return None, None

        try:
            consumer_key = keyring.get_password(self.app_name, KEY_CONSUMER_KEY)
            consumer_secret = keyring.get_password(self.app_name, KEY_CONSUMER_SECRET)
            return consumer_key, consumer_secret
        except Exception:
            return None, None

    def get_credentials_from_env(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Retrieve credentials from environment variables.

        Returns:
            Tuple of (consumer_key, consumer_secret) or (None, None) if not found
        """
        consumer_key = os.environ.get("MSR_CONSUMER_KEY")
        consumer_secret = os.environ.get("MSR_CONSUMER_SECRET")
        return consumer_key, consumer_secret

    def get_credentials(self) -> Tuple[str, str]:
        """
        Get credentials from the best available source.

        Priority:
        1. System keyring
        2. Environment variables

        Returns:
            Tuple of (consumer_key, consumer_secret)

        Raises:
            ValueError: If credentials cannot be found from any source
        """
        # Try keyring first
        consumer_key, consumer_secret = self.get_credentials_from_keyring()
        if consumer_key and consumer_secret:
            return consumer_key, consumer_secret

        # Fall back to environment variables
        consumer_key, consumer_secret = self.get_credentials_from_env()
        if consumer_key and consumer_secret:
            return consumer_key, consumer_secret

        # No credentials found
        raise ValueError(
            "No credentials found. Run with --configure to set up credentials, "
            "or set MSR_CONSUMER_KEY and MSR_CONSUMER_SECRET environment variables."
        )

    def store_credentials(self, consumer_key: str, consumer_secret: str) -> bool:
        """
        Store credentials in system keyring.

        Args:
            consumer_key: OAuth consumer key
            consumer_secret: OAuth consumer secret

        Returns:
            True if stored successfully, False otherwise
        """
        if not self.keyring_available():
            logger.warning(
                "Warning: System keyring not available. Cannot store credentials securely."
            )
            return False

        try:
            keyring.set_password(self.app_name, KEY_CONSUMER_KEY, consumer_key)
            keyring.set_password(self.app_name, KEY_CONSUMER_SECRET, consumer_secret)
            return True
        except Exception as e:
            logger.warning(f"Warning: Failed to store credentials in keyring: {e}")
            return False

    def delete_credentials(self) -> bool:
        """
        Delete credentials from system keyring.

        Returns:
            True if deleted successfully, False otherwise
        """
        if not self.keyring_available():
            return False

        try:
            keyring.delete_password(self.app_name, KEY_CONSUMER_KEY)
            keyring.delete_password(self.app_name, KEY_CONSUMER_SECRET)
            return True
        except Exception:
            return False

    def has_stored_credentials(self) -> bool:
        """
        Check if credentials are stored in keyring.

        Returns:
            True if credentials exist in keyring
        """
        consumer_key, consumer_secret = self.get_credentials_from_keyring()
        return bool(consumer_key and consumer_secret)

    def status(self) -> CredentialStatus:
        """Report which credential sources are available and configured."""
        keyring_key, keyring_secret = self.get_credentials_from_keyring()
        env_key, env_secret = self.get_credentials_from_env()
        return CredentialStatus(
            keyring_available=self.keyring_available(),
            in_keyring=bool(keyring_key and keyring_secret),
            in_environment=bool(env_key and env_secret),
        )


def get_credential_manager() -> CredentialManager:
    """Get a configured credential manager instance."""
    return CredentialManager()
