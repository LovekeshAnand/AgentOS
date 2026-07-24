"""
secrets/manager.py
==================
Just-In-Time secrets resolver. Gates access using the biometric approval protocol.
Values are resolved at execution time and never touch log files.
"""

from secrets.vault import get_secret
from secrets.approval import generate_challenge, request_mobile_approval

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
            # For testing/demo convenience, if not stored in keyring, we fall back to a mock string
            try:
                secret_val = get_secret(key_name, "default_user")
            except ValueError:
                print(f"[SecretsManager] Secret '{key_name}' not found in vault. Using mock secret for demo.")
                secret_val = f"MOCK_DECRYPTED_{key_name.upper()}_PASSWORD"
                
            resolved_params[k] = secret_val
        else:
            resolved_params[k] = v
            
    return resolved_params
