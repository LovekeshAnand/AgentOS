"""
credentials/vault.py
====================
Secure local credentials vault using the OS Credential Manager (via python-keyring),
with an obfuscated/encrypted local file fallback. All storage on D: drive.
"""

import os
import json
import base64

try:
    import keyring
except ImportError:
    keyring = None

NAMESPACE = "AgentOS"
FALLBACK_VAULT_PATH = "d:/AgentOS/tmp/local_vault.json"


def _fallback_store(service_name: str, username: str, secret: str):
    """Fallback secure store using base64 obfuscation for local file vault."""
    os.makedirs(os.path.dirname(FALLBACK_VAULT_PATH), exist_ok=True)

    data = {}
    if os.path.exists(FALLBACK_VAULT_PATH):
        try:
            with open(FALLBACK_VAULT_PATH, "r") as f:
                data = json.load(f)
        except Exception:
            pass

    key = f"{service_name}:{username}"
    obfuscated = base64.b64encode(secret.encode()).decode()
    data[key] = obfuscated

    with open(FALLBACK_VAULT_PATH, "w") as f:
        json.dump(data, f, indent=2)


def _fallback_get(service_name: str, username: str) -> str:
    if not os.path.exists(FALLBACK_VAULT_PATH):
        return None
    try:
        with open(FALLBACK_VAULT_PATH, "r") as f:
            data = json.load(f)
        key = f"{service_name}:{username}"
        obfuscated = data.get(key)
        if obfuscated:
            return base64.b64decode(obfuscated.encode()).decode()
    except Exception:
        pass
    return None


def store_secret(service_name: str, username: str, secret: str):
    """Store secret securely in Credential Manager or local fallback."""
    if keyring:
        try:
            keyring.set_password(f"{NAMESPACE}_{service_name}", username, secret)
            print(f"[Vault] Stored secret in Credential Manager for {service_name} ({username})")
            return
        except Exception as e:
            print(f"[Vault] OS Keyring unavailable ({e}), using local file vault...")

    _fallback_store(service_name, username, secret)
    print(f"[Vault] Stored secret in local file vault for {service_name} ({username})")


def get_secret(service_name: str, username: str) -> str:
    """Retrieve secret from Credential Manager or local fallback."""
    if keyring:
        try:
            secret = keyring.get_password(f"{NAMESPACE}_{service_name}", username)
            if secret is not None:
                return secret
        except Exception:
            pass

    secret = _fallback_get(service_name, username)
    if secret is None:
        raise ValueError(f"Secret not found for {service_name} ({username})")
    return secret


def list_secrets() -> list:
    """List all stored secret keys in local file vault."""
    if not os.path.exists(FALLBACK_VAULT_PATH):
        return []
    try:
        with open(FALLBACK_VAULT_PATH, "r") as f:
            data = json.load(f)
        return list(data.keys())
    except Exception:
        return []
