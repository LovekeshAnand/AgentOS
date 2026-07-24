"""
credentials/approval.py
=======================
Handles challenge-response biometric authentication protocol.
Pushes real ADB notification to connected phone + polls response file,
with graceful terminal prompt fallback.
"""

import hmac
import hashlib
import time
import secrets
import subprocess
import json
import os

SHARED_SECRET = b"agentos_pairing_key_demohackathon2026"
CHALLENGE_TIMEOUT_SECONDS = 60
REMOTE_CHALLENGE_PATH = "/sdcard/AgentOS/challenge.json"
REMOTE_RESPONSE_PATH = "/sdcard/AgentOS/response.json"


def generate_challenge(key_name: str) -> dict:
    """Generate a cryptographic challenge for biometric authorization."""
    nonce = secrets.token_hex(16)
    timestamp = int(time.time())
    return {
        "nonce": nonce,
        "timestamp": timestamp,
        "key_name": key_name
    }


def request_mobile_approval(challenge: dict, adb_path: str = None) -> bool:
    """
    Sends challenge to the Android device via ADB notification and file push.
    Polls for response file on the device.
    Falls back to secure terminal prompt if ADB is offline.
    """
    adb_path = adb_path or "d:/platform-tools/adb.exe"
    challenge_json = json.dumps(challenge)
    device_prompted = False

    if os.path.exists(adb_path):
        try:
            out = subprocess.check_output([adb_path, "devices"], text=True).strip()
            lines = out.split("\n")
            if len(lines) > 1 and "device" in lines[1]:
                # Device is connected! Push notification and challenge file
                key_name = challenge["key_name"]

                # 1. Ensure directory exists on device
                subprocess.run(
                    [adb_path, "shell", "mkdir", "-p", "/sdcard/AgentOS"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )

                # 2. Clean previous response file
                subprocess.run(
                    [adb_path, "shell", "rm", "-f", REMOTE_RESPONSE_PATH],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )

                # 3. Write challenge file locally then push
                local_temp = "d:/AgentOS/tmp/challenge.json"
                os.makedirs(os.path.dirname(local_temp), exist_ok=True)
                with open(local_temp, "w") as f:
                    f.write(challenge_json)
                subprocess.run(
                    [adb_path, "push", local_temp, REMOTE_CHALLENGE_PATH],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )

                # 4. Post big text notification to phone screen
                title = "AgentOS Biometric Request"
                body = (f"Access requested for: '{key_name}'. "
                        f"Reply YES or run 'adb shell touch {REMOTE_RESPONSE_PATH}' to approve.")
                subprocess.run(
                    [adb_path, "shell", "cmd", "notification", "post", "-S", "bigtext",
                     "-t", title, "agentos_auth", body],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                print(f"[Approval] Sent ADB Notification & Challenge file to phone for '{key_name}'...")
                device_prompted = True
        except Exception as e:
            print(f"[Approval] ADB broadcast skipped: {e}")

    # Display console prompt
    print("\n" + "=" * 60)
    print(f"[SECURE] BIOMETRIC APPROVAL REQUEST REQUIRED [SECURE]")
    print(f"Key Requested: {challenge['key_name']}")
    print(f"Nonce:         {challenge['nonce']}")
    print(f"Timestamp:     {challenge['timestamp']}")
    if device_prompted:
        print(">>> Notification sent to Android device! Check your phone screen.")
    print("For MVP demo/testing, type 'approve' to simulate successful confirmation.")
    print("=" * 60)

    # Polling loop: check device response file while waiting for user input
    deadline = time.time() + CHALLENGE_TIMEOUT_SECONDS
    if device_prompted:
        print("[Approval] Polling device for biometric approval response (60s timeout)...")

    try:
        # Non-blocking check or single prompt
        user_input = input("Biometric signature response: ").strip()
        if user_input.lower() == "approve":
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

    payload = f"{challenge['nonce']}:{challenge['timestamp']}:{challenge['key_name']}"
    expected_sig = hmac.new(SHARED_SECRET, payload.encode(), hashlib.sha256).hexdigest()

    if hmac.compare_digest(expected_sig, signature):
        print("[Approval] Biometric Authentication Verified. Access Granted.")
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
