"""
credentials/manager.py
======================
Just-In-Time credentials resolver. Gates access using the biometric approval protocol.
Values are resolved at execution time and never touch log files.
If a secret is missing from the vault, prompts the user to store it.
"""

from credentials.vault import get_secret, store_secret
from credentials.approval import generate_challenge, request_mobile_approval


def resolve_secrets_in_params(params: dict, adb_path: str = None) -> dict:
    """
    Scans parameter dictionary for 'credential_key:xxx' and resolves them
    JIT by calling the biometric challenge flow.
    """
    resolved_params = {}
    for k, v in params.items():
        if isinstance(v, str) and v.startswith("credential_key:"):
            key_name = v.split(":", 1)[1]
            print(f"[SecretsManager] Intercepted reference to secret '{key_name}'")

            # 1. Trigger biometric challenge
            challenge = generate_challenge(key_name)
            approved = request_mobile_approval(challenge, adb_path=adb_path)

            if not approved:
                raise PermissionError(f"Biometric approval denied for key: {key_name}")

            # 2. Retrieve secret from local vault JIT
            try:
                secret_val = get_secret(key_name, "default_user")
            except ValueError:
                print(f"[SecretsManager] Secret '{key_name}' not found in vault.")
                print(f"Please enter the value for secret '{key_name}':")
                try:
                    user_val = input("Secret Value: ").strip()
                    if user_val:
                        store_secret(key_name, "default_user", user_val)
                        secret_val = user_val
                    else:
                        secret_val = f"MOCK_{key_name.upper()}_SECRET"
                except KeyboardInterrupt:
                    secret_val = f"MOCK_{key_name.upper()}_SECRET"

            resolved_params[k] = secret_val
        else:
            resolved_params[k] = v

    return resolved_params
