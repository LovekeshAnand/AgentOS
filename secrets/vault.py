"""
secrets/vault.py
================
Secure local credentials vault using the OS Credential Manager (via python-keyring).
"""

import keyring

NAMESPACE = "AgentOS"

def store_secret(service_name: str, username: str, secret: str):
    """Store secret securely in Windows Credential Manager."""
    keyring.set_password(f"{NAMESPACE}_{service_name}", username, secret)
    print(f"[Vault] Successfully stored secret for {service_name} ({username})")

def get_secret(service_name: str, username: str) -> str:
    """Retrieve secret from Windows Credential Manager."""
    secret = keyring.get_password(f"{NAMESPACE}_{service_name}", username)
    if secret is None:
        raise ValueError(f"Secret not found for {service_name} ({username})")
    return secret

def delete_secret(service_name: str, username: str):
    """Remove secret from OS vault."""
    try:
        keyring.delete_password(f"{NAMESPACE}_{service_name}", username)
        print(f"[Vault] Deleted secret for {service_name} ({username})")
    except Exception as e:
        print(f"[Vault] Failed to delete secret: {e}")
