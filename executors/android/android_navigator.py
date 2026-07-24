"""
executors/android/android_navigator.py
======================================
Android implementation of the ScreenNavigator interface.
Uses ADB for device control and OpenRouter vision for element finding.
Falls back to UI Automator XML parsing for apps with good accessibility labels.
"""

import time
from pathlib import Path
from executors.screen_navigator import ScreenNavigator
from executors.android.adb_bridge import ADBBridge
from executors.android.ui_parser import parse_xml_to_compact_list, get_center_coords, format_compact_list_for_llm


SCREENSHOT_PATH = "d:/AgentOS/tmp/android_screen.png"
UI_DUMP_PATH = "d:/AgentOS/tmp/screen_dump.xml"


class AndroidNavigator(ScreenNavigator):
    """Vision-driven Android screen navigator with XML fast-path fallback."""

    def __init__(self, vision_client, adb_path: str = "d:/platform-tools/adb.exe"):
        super().__init__(vision_client)
        self.adb = ADBBridge(adb_path)

    def screenshot(self) -> Path:
        """Capture Android screen via ADB screencap."""
        self.adb.screenshot(SCREENSHOT_PATH)
        return Path(SCREENSHOT_PATH)

    def tap(self, x: int, y: int):
        """Tap at coordinates via ADB."""
        self.adb.tap(x, y)

    def type_text(self, text: str):
        """Type text via ADB input."""
        self.adb.type_text(text)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
        """Swipe via ADB input."""
        self.adb.swipe(x1, y1, x2, y2, duration_ms)

    def press_key(self, key: str):
        """Send keypress via ADB."""
        self.adb.press_key(key)

    def back(self):
        """Press Android back button."""
        self.adb.back()

    def home(self):
        """Press Android home button."""
        self.adb.home()

    def get_active_window(self) -> str:
        """Get the currently focused Android app."""
        return self.adb.get_current_package()

    def open_app(self, package: str):
        """Launch an app by package name."""
        self.adb.launch_app(package)
        time.sleep(2)  # Wait for launch animation

    # ── Hybrid element finding ────────────────────────────────────────────────

    async def find_and_tap(self, description: str) -> bool:
        """
        Hybrid approach:
        1. Try XML-based element matching first (fast, ~200ms)
        2. If no match found, fall back to vision-based finding (~1-3s)
        """
        # Fast path: try UI Automator XML first
        xml_result = self._try_xml_match(description)
        if xml_result:
            x, y = xml_result
            print(f"[AndroidNav] XML match for '{description}' at ({x}, {y})")
            self.tap(x, y)
            return True

        # Slow path: vision-based finding
        print(f"[AndroidNav] XML miss — using vision for '{description}'...")
        return await super().find_and_tap(description)

    def _try_xml_match(self, description: str) -> tuple | None:
        """
        Try to find element via UI Automator XML dump.
        Returns (x, y) tuple if found, None otherwise.
        """
        try:
            self.adb.dump_ui(UI_DUMP_PATH)
            elements = parse_xml_to_compact_list(UI_DUMP_PATH)
            if not elements:
                return None

            desc_lower = description.lower()
            for el in elements:
                text = (el.get("text", "") or "").lower()
                content_desc = (el.get("content_desc", "") or "").lower()
                resource_id = (el.get("resource_id", "") or "").lower()

                if (desc_lower in text or
                    desc_lower in content_desc or
                    desc_lower in resource_id or
                    text in desc_lower):
                    bounds = el.get("bounds", "")
                    if bounds:
                        cx, cy = get_center_coords(bounds)
                        return (cx, cy)
        except Exception as e:
            print(f"[AndroidNav] XML parse error: {e}")

        return None
