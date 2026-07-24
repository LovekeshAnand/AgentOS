"""
executors/windows/windows_navigator.py
======================================
Windows ScreenNavigator — delegates to DesktopEngine for fast native control,
keeps OpenRouter vision for element finding and permission-dialog monitoring.
"""

import os
import time
from pathlib import Path
from executors.screen_navigator import ScreenNavigator
from executors.windows.desktop_engine import DesktopEngine

SCREENSHOT_PATH = "d:/AgentOS/tmp/windows_screen.png"


class WindowsNavigator(ScreenNavigator):
    """Vision-driven Windows desktop navigator backed by DesktopEngine."""

    def __init__(self, vision_client):
        super().__init__(vision_client)
        self.engine = DesktopEngine()

    def screenshot(self) -> Path:
        return self.engine.screenshot(SCREENSHOT_PATH)

    def tap(self, x: int, y: int):
        print(f"[WinNav] Click ({x}, {y})")
        self.engine.click(x, y)

    def double_click(self, x: int, y: int):
        print(f"[WinNav] Double-click ({x}, {y})")
        self.engine.double_click(x, y)

    def right_click(self, x: int, y: int):
        print(f"[WinNav] Right-click ({x}, {y})")
        self.engine.click(x, y, button="right")

    def type_text(self, text: str, target: str = None, press_enter: bool = True):
        print(f"[WinNav] Typing into '{target}': '{text[:50]}{'...' if len(text) > 50 else ''}'")

        target_app = "antigravity"
        if target:
            tl = target.lower()
            if "notepad" in tl:
                target_app = "notepad"
            elif "antigravity" not in tl:
                target_app = target

        self.focus_window(target_app)
        time.sleep(0.8)

        # Antigravity: Ctrl+L to focus AI prompt panel
        if "antigravity" in target_app.lower() or (target and "antigravity" in target.lower()):
            print("[WinNav] Ctrl+L → AI prompt panel")
            self.engine.hotkey("ctrl", "l")
            time.sleep(0.5)

        self.engine.type_text(text, use_clipboard=True)
        print("[WinNav] Text pasted via clipboard")

        if press_enter:
            time.sleep(0.3)
            self.press_key("enter")
            print("[WinNav] Enter submitted")

    def focus_window(self, title_substring: str, workspace: str = None) -> bool:
        return self.engine.focus_window(title_substring, workspace)

    def open_app(self, app_name: str, path: str = None):
        self.engine.open_app(app_name, path)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
        self.engine.swipe(x1, y1, x2, y2, duration_ms)

    def scroll(self, clicks: int, x: int = None, y: int = None):
        self.engine.scroll(clicks, x=x, y=y)

    def press_key(self, key: str):
        print(f"[WinNav] Key: {key}")
        self.engine.press_key(key)

    def hotkey(self, *keys):
        print(f"[WinNav] Hotkey: {'+'.join(keys)}")
        self.engine.hotkey(*keys)

    def back(self):
        self.engine.hotkey("alt", "left")

    def home(self):
        self.engine.hotkey("win", "d")

    def get_active_window(self) -> str:
        return self.engine.get_active_window_title()

    def run_powershell(self, script: str) -> str:
        return self.engine.run_powershell(script)

    def click_window_center(self, title_substring: str) -> bool:
        windows = self.engine.list_windows()
        needle = title_substring.lower()
        for w in windows:
            if needle in w["title"].lower():
                cx = w["left"] + w["width"] // 2
                cy = w["top"] + w["height"] // 2
                self.tap(cx, cy)
                return True
        return False

    async def autonomous_vision_monitor(
        self,
        target_goal: str = "Allow permissions and complete task",
        max_checks: int = 12,
    ) -> bool:
        """Vision loop: detect permission dialogs and auto-click Allow/Approve."""
        print(f"[WinNav] Vision monitor: '{target_goal}'")
        consecutive_no_dialog = 0

        for check_idx in range(1, max_checks + 1):
            time.sleep(2.0)
            shot_path = self.screenshot()

            if not getattr(self, "vision", None):
                continue

            element = (
                "Permission or confirmation dialog button labeled Allow, Approve, "
                "Grant, Yes, Proceed, Always Allow, Accept, Run, Continue, or Save"
            )
            try:
                result = await self.vision.find_element_coordinates(str(shot_path), element)
                if result and result.get("found"):
                    x, y = result["x"], result["y"]
                    print(f"[WinNav] Permission button at ({x}, {y}) — clicking")
                    self.tap(x, y)
                    consecutive_no_dialog = 0
                    time.sleep(0.8)
                else:
                    consecutive_no_dialog += 1
                    print(f"[WinNav] Check {check_idx}/{max_checks}: no dialog ({consecutive_no_dialog}/4)")
                    if consecutive_no_dialog >= 4 and check_idx >= 5:
                        print("[WinNav] Vision monitor complete — no dialogs")
                        break
            except Exception as e:
                print(f"[WinNav] Vision monitor notice: {e}")

        return True
