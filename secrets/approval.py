"""
secrets/approval.py
===================
Handles the challenge-response biometric authentication protocol.
Validates requests against nonce and timestamp expiry.
"""

import hmac
import hashlib
import time
import secrets
import subprocess
import json
import os

# Secret shared key between laptop agent and mobile companion (established during pairing)
SHARED_SECRET = b"agentos_pairing_key_demohackathon2026"
CHALLENGE_TIMEOUT_SECONDS = 60

def generate_challenge(key_name: str) -> dict:
    """Generate a cryptographic challenge for biometric authorization."""
    nonce = secrets.token_hex(16)
    timestamp = int(time.time())
    
    challenge = {
        "nonce": nonce,
        "timestamp": timestamp,
        "key_name": key_name
    }
    return challenge

def request_mobile_approval(challenge: dict, adb_path: str = None) -> bool:
    """
    Sends challenge to the Android device via ADB Intent broadcast.
    Falls back to a secure terminal prompt if ADB is offline or device not found.
    """
    challenge_json = json.dumps(challenge)
    device_prompted = False

    if adb_path and os.path.exists(adb_path):
        try:
            # Check if device is connected
            out = subprocess.check_output([adb_path, "devices"]).decode()
            lines = out.strip().split("\n")
            if len(lines) > 1 and "device" in lines[1]:
                # Send broadcase intent to Android companion app containing challenge
                # Companion app would run BiometricPrompt(fingerprint) on receiving this broadcast
                cmd = [
                    adb_path, "shell", "am", "broadcast", 
                    "-a", "com.agentos.auth.BIOMETRIC_REQUEST",
                    "--es", "challenge", challenge_json
                ]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                print(f"[Approval] Sent Biometric Intent to connected ADB device for key '{challenge['key_name']}'...")
                device_prompted = True
        except Exception as e:
            print(f"[Approval] ADB broadcast skipped: {e}")

    # Terminal manual fallback or simulation loop
    print("\n" + "=" * 60)
    print(f"🔒  BIOMETRIC APPROVAL REQUEST REQUIRED  🔒")
    print(f"Key Requested: {challenge['key_name']}")
    print(f"Nonce:         {challenge['nonce']}")
    print(f"Timestamp:     {challenge['timestamp']}")
    if device_prompted:
        print(">>> Press approve fingerprint on your Android device.")
    print("For MVP demo/testing, type 'approve' to simulate successful biometric confirmation.")
    print("=" * 60)
    
    # Wait for input (simulates waiting for socket callback/file pull)
    try:
        user_input = input("Biometric signature response: ").strip()
        if user_input.lower() == "approve":
            # Generate valid simulated signature response
            payload = f"{challenge['nonce']}:{challenge['timestamp']}:{challenge['key_name']}"
            signature = hmac.new(SHARED_SECRET, payload.encode(), hashlib.sha256).hexdigest()
            return verify_approval(challenge, signature)
    except KeyboardInterrupt:
        pass
        
    return False

def verify_approval(challenge: dict, signature: str) -> bool:
    """Verifies HMAC signature, checks nonce matching and timestamp window."""
    current_time = int(time.time())
    if current_time - challenge["timestamp"] > CHALLENGE_TIMEOUT_SECONDS:
        print("[Approval] Authentication Denied: Challenge expired.")
        return False

    # Compute expected signature
    payload = f"{challenge['nonce']}:{challenge['timestamp']}:{challenge['key_name']}"
    expected_sig = hmac.new(SHARED_SECRET, payload.encode(), hashlib.sha256).hexdigest()

    if hmac.compare_digest(expected_sig, signature):
        print("[Approval] Biometric Authentication Verified. Access Granted.")
        # Write to secure audit trail (keys, not values)
        log_audit_access(challenge["key_name"])
        return True
        
    print("[Approval] Authentication Denied: Invalid signature.")
    return False

def log_audit_access(key_name: str):
    log_file = "d:/AgentOS/agentos_audit.log"
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    with open(log_file, "a") as f:
        f.write(f"[{datetime_str()}] Secret Accessed: {key_name} (authorized via biometrics)\n")

def datetime_str() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
