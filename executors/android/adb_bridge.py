"""
executors/android/adb_bridge.py
===============================
Subprocess wrapper around ADB command line utilities.
Handles all low-level device communication.
"""

import subprocess
import os
import time


class ADBBridge:
    def __init__(self, adb_path: str = "d:/platform-tools/adb.exe"):
        self.adb_path = adb_path

    def run_adb(self, args: list, timeout: int = 15) -> str:
        """Execute an ADB command and return stdout."""
        cmd = [self.adb_path] + args
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=timeout)
            return res.stdout.strip()
        except subprocess.TimeoutExpired:
            print(f"[ADB] Command timed out: {' '.join(cmd)}")
            return ""
        except subprocess.CalledProcessError as e:
            print(f"[ADB] Command failed: {' '.join(cmd)}")
            print(f"[ADB] Stderr: {e.stderr}")
            raise RuntimeError(e.stderr)

    def is_device_connected(self) -> bool:
        """Check if any device is connected and authorized."""
        try:
            out = self.run_adb(["devices"])
            lines = out.strip().split("\n")
            return len(lines) > 1 and "device" in lines[1]
        except Exception:
            return False

    # ── App lifecycle ─────────────────────────────────────────────────────────

    def launch_app(self, package: str):
        """Launch an app by package name."""
        print(f"[ADB] Launching package: {package}")
        self.run_adb(["shell", "monkey", "-p", package, "-c",
                       "android.intent.category.LAUNCHER", "1"])

    def force_stop(self, package: str):
        """Force stop an app."""
        print(f"[ADB] Force stopping package: {package}")
        self.run_adb(["shell", "am", "force-stop", package])

    def get_current_package(self) -> str:
        """Get the currently focused app package name."""
        try:
            out = self.run_adb(["shell", "dumpsys", "window", "displays"])
            for line in out.split("\n"):
                if "mCurrentFocus" in line or "mFocusedApp" in line:
                    # Extract package from something like:
                    # mCurrentFocus=Window{abc com.google.android.apps.messaging/...}
                    parts = line.split("/")
                    if len(parts) >= 1:
                        for part in parts[0].split():
                            if "." in part and not part.startswith("Window"):
                                return part
        except Exception:
            pass
        return "unknown"

    # ── Input actions ─────────────────────────────────────────────────────────

    def tap(self, x: int, y: int):
        """Tap at pixel coordinates."""
        print(f"[ADB] Tapping: ({x}, {y})")
        self.run_adb(["shell", "input", "tap", str(x), str(y)])

    def long_press(self, x: int, y: int, duration_ms: int = 1000):
        """Long press at coordinates."""
        print(f"[ADB] Long pressing: ({x}, {y}) for {duration_ms}ms")
        self.run_adb(["shell", "input", "swipe",
                       str(x), str(y), str(x), str(y), str(duration_ms)])

    def type_text(self, text: str):
        """Type text on the device. Handles spaces and special characters."""
        print(f"[ADB] Typing: '{text[:50]}{'...' if len(text) > 50 else ''}'")
        # Use broadcast intent for reliable text input with special chars
        escaped = text.replace("\\", "\\\\").replace("'", "\\'")
        try:
            self.run_adb(["shell", "am", "broadcast", "-a",
                           "ADB_INPUT_TEXT", "--es", "msg", escaped])
        except Exception:
            # Fallback to input text (spaces need encoding)
            escaped_text = text.replace(" ", "%s").replace("&", "\\&").replace(
                "<", "\\<").replace(">", "\\>").replace("(", "\\(").replace(")", "\\)")
            self.run_adb(["shell", "input", "text", escaped_text])

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
        """Swipe gesture."""
        print(f"[ADB] Swiping: ({x1},{y1}) -> ({x2},{y2}) [{duration_ms}ms]")
        self.run_adb(["shell", "input", "swipe",
                       str(x1), str(y1), str(x2), str(y2), str(duration_ms)])

    def keyevent(self, keycode: int):
        """Send a key event by numeric keycode."""
        self.run_adb(["shell", "input", "keyevent", str(keycode)])

    def press_key(self, key_name: str):
        """Send a named key press (BACK, HOME, ENTER, etc.)."""
        key_map = {
            "back": 4, "home": 3, "recent": 187, "enter": 66,
            "tab": 61, "delete": 67, "power": 26, "volume_up": 24,
            "volume_down": 25, "space": 62, "escape": 111,
        }
        code = key_map.get(key_name.lower(), None)
        if code:
            self.keyevent(code)
        else:
            print(f"[ADB] Unknown key: {key_name}")

    def back(self):
        """Press the back button."""
        self.keyevent(4)

    def home(self):
        """Press the home button."""
        self.keyevent(3)

    def recent_apps(self):
        """Show recent apps."""
        self.keyevent(187)

    # ── Screen capture ────────────────────────────────────────────────────────

    def screenshot(self, local_dest: str = "d:/AgentOS/tmp/android_screen.png") -> str:
        """Take a screenshot and pull it to the local machine."""
        os.makedirs(os.path.dirname(local_dest), exist_ok=True)
        try:
            self.run_adb(["shell", "screencap", "-p", "/sdcard/agentos_screen.png"])
            self.run_adb(["pull", "/sdcard/agentos_screen.png", local_dest])
            return local_dest
        except Exception as e:
            print(f"[ADB] Screenshot failed: {e}")
            return local_dest

    def dump_ui(self, local_dest: str):
        """Dump UI XML from Android screen and pull to local machine."""
        os.makedirs(os.path.dirname(local_dest), exist_ok=True)
        try:
            self.run_adb(["shell", "uiautomator", "dump", "/sdcard/window_dump.xml"])
            self.run_adb(["pull", "/sdcard/window_dump.xml", local_dest])
        except Exception as e:
            print(f"[ADB] UI dump failed: {e}")

    # ── Notifications ─────────────────────────────────────────────────────────

    def send_notification(self, title: str, body: str, tag: str = "agentos"):
        """Push a notification to the device."""
        try:
            self.run_adb(["shell", "cmd", "notification", "post", "-S", "bigtext",
                           "-t", title, tag, body])
            print(f"[ADB] Notification sent: '{title}'")
        except Exception as e:
            print(f"[ADB] Notification failed: {e}")

    def push_file(self, local_path: str, remote_path: str):
        """Push a file to the device."""
        self.run_adb(["push", local_path, remote_path])

    def pull_file(self, remote_path: str, local_path: str) -> bool:
        """Pull a file from the device. Returns True if successful."""
        try:
            self.run_adb(["pull", remote_path, local_path])
            return True
        except Exception:
            return False

    def file_exists_on_device(self, remote_path: str) -> bool:
        """Check if a file exists on the device."""
        try:
            out = self.run_adb(["shell", f"test -f {remote_path} && echo YES || echo NO"])
            return "YES" in out
        except Exception:
            return False
