"""
executors/screen_navigator.py
=============================
Abstract base class defining the unified screen navigation interface.
Implements the vision loop with stuck detection and senior-LLM escalation.

Loop: screenshot → vision → act → repeat
Stuck: same action 3x in a row → escalate to OpenRouter senior LLM
"""

import asyncio
import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from collections import deque


class ScreenNavigator(ABC):
    """
    Platform-agnostic screen navigation interface.
    Implements the screenshot → vision → act loop with self-healing.
    """

    def __init__(self, vision_client):
        self.vision = vision_client

    # ── Abstract interface (platform-specific) ────────────────────────────────

    @abstractmethod
    def screenshot(self) -> Path:
        """Capture the current screen to a local PNG file. Returns the file path."""
        ...

    @abstractmethod
    def tap(self, x: int, y: int):
        """Click/tap at the given pixel coordinates."""
        ...

    @abstractmethod
    def type_text(self, text: str):
        """Type text via keyboard input."""
        ...

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
        """Swipe/drag gesture from (x1,y1) to (x2,y2)."""
        ...

    @abstractmethod
    def press_key(self, key: str):
        """Send a keypress (Enter, Escape, Tab, Back, Home, etc.)."""
        ...

    @abstractmethod
    def back(self):
        """Platform back action (Android back button / Alt+Left on Windows)."""
        ...

    @abstractmethod
    def home(self):
        """Go to home screen / desktop."""
        ...

    @abstractmethod
    def get_active_window(self) -> str:
        """Return the currently focused app/window name."""
        ...

    def focus_window(self, title_substring: str, workspace: str = None) -> bool:
        """Bring a window to foreground — override in platform navigator."""
        return False

    # ── Vision-driven: find and tap ───────────────────────────────────────────

    async def find_and_tap(self, description: str) -> bool:
        """
        Take a screenshot, use OpenCV contour detection for inputs/buttons + VLM Vision fallback,
        and tap at the returned coordinates.
        """
        print(f"[Navigator] Looking for: '{description}'...")
        screenshot_path = self.screenshot()

        # 1. Try local OpenCV contour detection for input fields
        desc_lower = description.lower()
        if any(k in desc_lower for k in ["text box", "input field", "input box", "search bar", "message text"]):
            try:
                import sys
                if "d:/AgentOS/engine" not in sys.path:
                    sys.path.insert(0, "d:/AgentOS/engine")
                import cv_ui_integration
                detector = cv_ui_integration.UIElementDetector()
                inputs = detector._detect_inputs_with_opencv(str(screenshot_path))
                if inputs:
                    target_inp = None
                    if "top" in desc_lower or "search" in desc_lower:
                        target_inp = min(inputs, key=lambda i: i.center_y)
                    elif "bottom" in desc_lower or "message" in desc_lower:
                        target_inp = max(inputs, key=lambda i: i.center_y)
                    else:
                        target_inp = inputs[0]

                    if target_inp:
                        cx, cy = target_inp.center_x, target_inp.center_y
                        print(f"[Navigator] OpenCV detected '{target_inp.label}' at ({cx}, {cy})")
                        self.tap(cx, cy)
                        return True
            except Exception as e:
                print(f"[Navigator] OpenCV contour note: {e}")

        # 2. VLM Vision Grounding Fallback
        result = await self.vision.find_element_coordinates(
            str(screenshot_path), description
        )
        if result["found"]:
            x, y = result["x"], result["y"]
            conf = result["confidence"]
            elem = result["element"]
            print(f"[Navigator] Found '{elem}' at ({x}, {y}) [conf: {conf:.2f}]")
            self.tap(x, y)
            return True
        else:
            print(f"[Navigator] Element '{description}' not found on screen")
            return False

    # ── Core autonomous navigation loop ───────────────────────────────────────

    async def navigate_to(self, target: str, max_steps: int = 15,
                          target_app: str = None) -> bool:
        """
        Autonomous navigation loop with self-healing stuck detection:
        1. Screenshot the current screen
        2. Detect active window — force-focus target app if it's buried
        3. Ask the vision model what to do next (NAVIGATOR_STEP_PROMPT)
        4. Execute the action
        5. If same action repeats 3x → escalate to senior LLM
        6. Repeat until target reached or max_steps exceeded
        """
        from brain.prompts import NAVIGATOR_STEP_PROMPT, NAVIGATOR_STUCK_PROMPT

        print(f"[Navigator] >> Starting: '{target}'")

        # Infer target app from goal if not explicitly provided
        _goal_lower = target.lower()
        if target_app is None:
            if any(k in _goal_lower for k in ("youtube", "chrome", "browser", "google", "search", "web", "http")):
                target_app = "chrome"
            elif any(k in _goal_lower for k in ("notepad",)):
                target_app = "notepad"
            elif any(k in _goal_lower for k in ("spotify",)):
                target_app = "spotify"
            # Leave None for generic desktop tasks

        # Track recent actions for stuck detection
        action_history = deque(maxlen=10)  # full history for escalation
        recent_fingerprints = deque(maxlen=3)  # last 3 action fingerprints

        for step_num in range(max_steps):
            # ── Step 0: Ensure target app is in foreground ────────────────
            if target_app:
                active = self.get_active_window().lower()
                is_target = target_app.lower() in active
                # Common wrong windows to detect
                wrong_window = any(k in active for k in [
                    "code", "vscode", "visual studio", "powershell", "cmd",
                    "terminal", "zbook", "antigravity", "explorer"
                ])
                if not is_target and (wrong_window or step_num == 0):
                    print(f"[Navigator] Active window is '{self.get_active_window()}' — forcing {target_app} to front")
                    self.focus_window(target_app)
                    import asyncio as _aio
                    await _aio.sleep(0.5)

            screenshot_path = self.screenshot()
            active_window = self.get_active_window()
            recent_list = list(action_history)[-5:]

            # ── Build step prompt ─────────────────────────────────────────
            step_instruction = NAVIGATOR_STEP_PROMPT.format(
                goal=target,
                step_count=step_num + 1,
                recent_actions=json.dumps(recent_list) if recent_list else "none yet",
                active_window=active_window
            )

            # ── Call vision model ─────────────────────────────────────────
            try:
                response = await self.vision.analyze_screenshot(
                    str(screenshot_path), step_instruction
                )
            except Exception as e:
                print(f"[Navigator] Vision error: {e}")
                await asyncio.sleep(0.5)
                continue

            # ── Parse response ────────────────────────────────────────────
            data = self._parse_action(response)
            if data is None:
                print(f"[Navigator] Step {step_num+1}: Parse failed, continuing...")
                await asyncio.sleep(0.3)
                continue

            data = self._normalize_action(data, target_app)

            # ── Check if goal reached ─────────────────────────────────────
            if data.get("reached"):
                # Validate: don't accept "reached" if we're still in wrong app
                if target_app:
                    active_now = self.get_active_window().lower()
                    if target_app.lower() not in active_now:
                        print(f"[Navigator] Rejecting false 'reached' — active window is '{active_now}', not {target_app}")
                        data["reached"] = False
                    else:
                        print(f"[Navigator] DONE: Goal reached: {data.get('reason', 'done')}")
                        return True
                else:
                    print(f"[Navigator] DONE: Goal reached: {data.get('reason', 'done')}")
                    return True

            action = data.get("action", "tap")
            reason = data.get("reason", "")
            print(f"[Navigator] Step {step_num+1}: {action} — {reason}")

            if action == "error":
                print(f"[Navigator] Vision provider unavailable: {reason}")
                return False

            # ── Stuck detection ───────────────────────────────────────────
            fingerprint = self._action_fingerprint(data)
            recent_fingerprints.append(fingerprint)
            if len(recent_fingerprints) == 3 and len(set(recent_fingerprints)) == 1:
                print(f"[Navigator] STUCK -- same action 3x. Escalating to senior LLM...")
                unstuck = await self._escalate_stuck(
                    screenshot_path, target, list(action_history), NAVIGATOR_STUCK_PROMPT
                )
                if unstuck:
                    data = self._normalize_action(unstuck, target_app)
                    action = data.get("action", "tap")
                    reason = data.get("reason", "senior LLM suggestion")
                    print(f"[Navigator] Senior LLM says: {action} — {reason}")
                    recent_fingerprints.clear()  # reset stuck counter

            # ── Handle focus_app action ───────────────────────────────────
            if action == "focus_app":
                app_to_focus = data.get("app", target_app or "chrome")
                print(f"[Navigator] focus_app: bringing '{app_to_focus}' to front")
                self.focus_window(app_to_focus)
                await asyncio.sleep(0.8)
                action_history.append({"step": step_num + 1, "action": action, "reason": reason, "executed": True})
                continue

            # ── Execute action ────────────────────────────────────────────
            executed = await self._execute_action(data, screenshot_path)
            action_history.append({
                "step": step_num + 1,
                "action": action,
                "reason": reason,
                "executed": executed
            })

            await asyncio.sleep(0.4)  # wait for screen to settle

        print(f"[Navigator] FAILED: Max steps ({max_steps}) reached without success")
        return False

    # ── Action execution dispatcher ───────────────────────────────────────────

    async def _execute_action(self, data: dict, screenshot_path: Path) -> bool:
        """Dispatch a parsed action dict to the correct navigator method."""
        action = data.get("action", "tap")

        try:
            if action in ("tap", "double_click", "right_click"):
                width, height = self.vision._get_image_size(str(screenshot_path))
                x, y = self.vision._grid_to_pixels(
                    data.get("grid_row", 5),
                    data.get("grid_col", 5),
                    width, height
                )
                if action == "tap":
                    self.tap(x, y)
                elif action == "double_click":
                    self.tap(x, y)
                    await asyncio.sleep(0.05)
                    self.tap(x, y)
                elif action == "right_click":
                    self._right_click(x, y)

            elif action == "type":
                text = data.get("text", "")
                if text:
                    self.type_text(text)

            elif action == "scroll_up":
                w, h = self.vision._get_image_size(str(screenshot_path))
                self.swipe(w // 2, h * 3 // 4, w // 2, h // 4)

            elif action == "scroll_down":
                w, h = self.vision._get_image_size(str(screenshot_path))
                self.swipe(w // 2, h // 4, w // 2, h * 3 // 4)

            elif action == "back":
                self.back()

            elif action == "home":
                self.home()

            elif action == "press_key":
                key = data.get("key", "enter")
                self.press_key(key)

            elif action == "hotkey":
                keys = data.get("keys", [])
                if keys and hasattr(self, "hotkey"):
                    self.hotkey(*keys)
                elif keys:
                    self.press_key("+".join(keys))

            elif action == "wait":
                await asyncio.sleep(data.get("seconds", 1.5))

            else:
                print(f"[Navigator] Unknown action '{action}', skipping.")
                return False

            return True

        except Exception as e:
            print(f"[Navigator] Action '{action}' error: {e}")
            return False

    # ── Senior LLM escalation ─────────────────────────────────────────────────

    async def _escalate_stuck(self, screenshot_path: Path, goal: str,
                               history: list, stuck_prompt_template: str) -> dict | None:
        """
        When stuck, call OpenRouter vision with the senior engineer prompt.
        Uses the vision model (already has screenshot access) to get unstuck.
        """
        if not getattr(self.vision, "allow_cloud_fallback", False):
            print("[Navigator] Skipping senior cloud escalation because cloud fallback is disabled")
            return None

        try:
            history_str = json.dumps(history[-6:], indent=2)
            instruction = stuck_prompt_template.format(
                goal=goal,
                action_history=history_str
            )
            response = await self.vision.analyze_screenshot(str(screenshot_path), instruction)
            parsed = self._parse_action(response)
            if parsed and "action" in parsed:
                print(f"[Navigator] Senior LLM action: {parsed}")
                return parsed
        except Exception as e:
            print(f"[Navigator] Senior LLM escalation failed: {e}")
        return None

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _action_fingerprint(self, data: dict) -> str:
        """Create a string fingerprint of an action for stuck detection."""
        action = data.get("action", "")
        row = data.get("grid_row", 0)
        col = data.get("grid_col", 0)
        text = data.get("text", "")
        key = data.get("key", "")
        return f"{action}:{row}:{col}:{text}:{key}"

    def _parse_action(self, raw: str) -> dict | None:
        """Robustly extract and parse JSON action from LLM response."""
        if not raw:
            return None
        text = raw.strip()

        # Strip markdown fences
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()

        # Find outermost JSON object
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            text = text[start:end]

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            try:
                cleaned = re.sub(r",\s*([}\]])", r"\1", text)
                return json.loads(cleaned)
            except Exception:
                return None

    def _normalize_action(self, data: dict, target_app: str = None) -> dict:
        """Normalize minor casing/format errors from local vision models."""
        action = str(data.get("action", "tap")).strip().lower()
        action = re.sub(r"[\s-]+", "_", action)
        aliases = {
            "doubleclick": "double_click",
            "double_tap": "double_click",
            "rightclick": "right_click",
            "scrollup": "scroll_up",
            "scrolldown": "scroll_down",
            "focuswindow": "focus_app",
        }
        action = aliases.get(action, action)

        # Some models append a grid coordinate to focus_app, e.g. focus_11.
        if action.startswith("focus_") and action != "focus_app":
            data.setdefault("app", target_app or "chrome")
            action = "focus_app"

        data["action"] = action
        return data

    def _right_click(self, x: int, y: int):
        """Right-click — override in platform navigator if supported."""
        self.tap(x, y)  # default: just tap

    # ── Screen change detection ───────────────────────────────────────────────

    async def wait_for_change(self, timeout: float = 5.0) -> bool:
        """Poll screenshots until the screen visually changes."""
        import hashlib

        initial_path = self.screenshot()
        with open(initial_path, "rb") as f:
            initial_hash = hashlib.md5(f.read()).hexdigest()

        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.4)
            current_path = self.screenshot()
            with open(current_path, "rb") as f:
                current_hash = hashlib.md5(f.read()).hexdigest()
            if current_hash != initial_hash:
                return True

        return False
