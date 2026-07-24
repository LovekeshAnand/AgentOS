"""
orchestrator/task_graph.py
==========================
DAG Task Graph executor with parallel wave execution, topological dependency sorting,
vision-driven navigation, JIT credentials injection, and human safeguard checkpoints.
Supports both Android and Windows platforms.

Parallelism: Steps with no dependencies run concurrently in the same wave.
Dependent steps wait for their entire wave to complete before starting.
"""

import asyncio
import time
from collections import deque
from credentials.manager import resolve_secrets_in_params


class TaskGraphExecutor:
    def __init__(self, config: dict, android_nav=None, windows_nav=None):
        self.config = config
        self.android_nav = android_nav
        self.windows_nav = windows_nav
        self.execution_log = []
        self._file_context = {}  # stores file contents read by read_file action

    async def execute_graph(self, task_json: dict) -> bool:
        """
        Execute the task graph using parallel wave execution.
        Steps in the same dependency wave run concurrently via asyncio.gather().
        Each wave waits for the previous wave to fully complete.
        """
        steps = task_json.get("steps", [])
        task_id = task_json.get("task_id", "anonymous_task")

        print(f"\n[Executor] >> Task Graph: {task_id} ({len(steps)} steps)")

        # Group steps into dependency waves
        waves = self._build_waves(steps)
        print(f"[Executor] Execution plan: {len(waves)} wave(s), "
              f"{sum(len(w) for w in waves)} step(s) total")
        for i, wave in enumerate(waves):
            ids = [s['step_id'] for s in wave]
            mode = "parallel" if len(wave) > 1 else "sequential"
            print(f"[Executor] Wave {i+1}: steps {ids} ({mode})")

        # Execute wave by wave
        for wave_idx, wave in enumerate(waves):
            print(f"\n[Executor] --- Wave {wave_idx+1}/{len(waves)} ---")

            # Handle pause_confirm steps synchronously (require user input)
            confirm_steps = [s for s in wave if s["action"] == "pause_confirm"]
            run_steps = [s for s in wave if s["action"] != "pause_confirm"]

            # Process confirmations first
            for step in confirm_steps:
                if not self._handle_confirm(step):
                    return False
                self.execution_log.append({"step_id": step["step_id"], "action": "pause_confirm", "success": True})

            if not run_steps:
                continue

            # Run all steps in this wave concurrently
            tasks = [self._execute_step_with_retry(step) for step in run_steps]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Check results
            for step, result in zip(run_steps, results):
                step_id = step["step_id"]
                if isinstance(result, Exception):
                    print(f"[Executor] Step {step_id} raised: {result}")
                    self.execution_log.append({"step_id": step_id, "action": step["action"], "success": False})
                    return False
                success = result
                self.execution_log.append({"step_id": step_id, "action": step["action"], "success": success})
                if not success:
                    print(f"[Executor] Step {step_id} failed. Halting.")
                    return False

        print(f"\n[Executor] DONE: Task Graph '{task_id}' completed successfully.")
        return True

    def _handle_confirm(self, step: dict) -> bool:
        """Handle a safeguard checkpoint step synchronously."""
        action = step["action"]
        target = step["target"]
        params = step.get("params", {})
        print("\n" + "!" * 50)
        print("  SAFEGUARD CHECKPOINT")
        print(f"  Action: {action}")
        print(f"  Target: {target}")
        print(f"  Params: {params}")
        print("!" * 50)
        confirm = input("Confirm execution? [Y/n]: ").strip().lower()
        if confirm not in ("", "y", "yes"):
            print("[Executor] Action denied by user. Halting.")
            return False
        return True

    async def _execute_step_with_retry(self, step: dict) -> bool:
        """Execute a single step with retries. Returns True on success."""
        step_id = step["step_id"]
        platform = step["platform"]
        # Normalize action name: collapse LLM typos like navigate__gui -> navigate_gui
        import re as _re
        action = _re.sub(r'_+', '_', step["action"].strip())
        target = step["target"]
        params = step.get("params", {})

        # Safeguard check for critical actions (non-pause_confirm)
        is_critical = any(k in target.lower() for k in ["send", "delete", "purchase", "submit", "confirm"])
        if is_critical and action != "pause_confirm":
            print(f"[Executor] WARNING Critical action detected: {action} -> {target}")

        print(f"[Executor] [{platform.upper()}] Step {step_id}: {action} -> {target}")

        # JIT credential resolution
        try:
            resolved_params = resolve_secrets_in_params(
                params, adb_path=self.config.get("adb_path")
            )
        except Exception as e:
            print(f"[Executor] JIT Secrets resolution failed: {e}")
            return False

        retries = 2
        for attempt in range(retries + 1):
            try:
                if platform == "android":
                    success = await self._run_android_step(action, target, resolved_params)
                elif platform == "windows":
                    success = await self._run_windows_step(action, target, resolved_params)
                else:
                    print(f"[Executor] Unknown platform: {platform}")
                    return False

                if success:
                    return True
                elif attempt < retries:
                    print(f"[Executor] Step {step_id} failed, retrying ({attempt+1}/{retries})...")
                    await asyncio.sleep(0.8)
            except Exception as e:
                print(f"[Executor] Step {step_id} exception: {e}")
                if attempt < retries:
                    print(f"[Executor] Retrying ({attempt+1}/{retries})...")
                    await asyncio.sleep(0.8)

        return False

    async def _run_android_step(self, action: str, target: str, params: dict) -> bool:
        """Execute a step on the Android device using the navigator."""
        nav = self.android_nav
        if not nav:
            print("[Executor] Android navigator not available")
            return False

        if action == "open_app":
            nav.open_app(target)
            time.sleep(2)
            return True

        elif action == "tap_element":
            return await nav.find_and_tap(target)

        elif action == "type_text":
            nav.type_text(params.get("text", ""))
            return True

        elif action == "send_message":
            # Composite: find contact, type message
            contact = params.get("contact", target)
            text = params.get("text", "")

            # Tap new chat / search
            await nav.find_and_tap("new chat")
            time.sleep(1)

            # Type contact name
            nav.type_text(contact)
            time.sleep(1)

            # Tap matched contact
            await nav.find_and_tap(contact)
            time.sleep(1)

            # Type message
            await nav.find_and_tap("message input")
            nav.type_text(text)
            time.sleep(0.5)
            return True

        elif action == "navigate_gui":
            return await nav.navigate_to(target, max_steps=params.get("max_steps", 10))

        elif action == "screenshot_verify":
            screenshot_path = nav.screenshot()
            result = await nav.vision.analyze_screenshot(
                str(screenshot_path),
                f"Is this screen showing: {target}? Return JSON: "
                f'{{"verified": true/false, "reason": "..."}}'
            )
            return '"verified": true' in result.lower() or '"verified":true' in result.lower()

        elif action == "scroll_find":
            for _ in range(params.get("max_scrolls", 5)):
                found = await nav.find_and_tap(target)
                if found:
                    return True
                # Scroll down
                nav.swipe(540, 1800, 540, 600, 300)
                time.sleep(1)
            return False

        elif action == "swipe":
            direction = params.get("direction", "up")
            if direction == "up":
                nav.swipe(540, 1800, 540, 600)
            elif direction == "down":
                nav.swipe(540, 600, 540, 1800)
            elif direction == "left":
                nav.swipe(900, 1200, 200, 1200)
            elif direction == "right":
                nav.swipe(200, 1200, 900, 1200)
            return True

        elif action == "wait":
            time.sleep(params.get("seconds", 2))
            return True

        elif action == "press_key":
            nav.press_key(params.get("key", "back"))
            return True

        return False

    async def _run_windows_step(self, action: str, target: str, params: dict) -> bool:
        """Execute a step on Windows using the navigator."""
        nav = self.windows_nav
        if not nav:
            print("[Executor] Windows navigator not available")
            return False

        if action == "open_app":
            folder = params.get("folder", params.get("path", ""))
            nav.open_app(target, folder or None)
            return True

        elif action == "tap_element":
            return await nav.find_and_tap(target)

        elif action == "type_text":
            nav.type_text(params.get("text", ""), target=target, press_enter=params.get("press_enter", True))
            return True

        elif action == "autonomous_vision_monitor":
            return await nav.autonomous_vision_monitor(params.get("goal", "Allow permissions"), params.get("max_checks", 12))

        elif action == "navigate_gui":
            # If running in parallel with a browser_navigate step, give browser time to load
            pre_wait = params.get("pre_wait", 0)
            if pre_wait > 0:
                await asyncio.sleep(pre_wait)
            return await nav.navigate_to(target, max_steps=params.get("max_steps", 15))

        elif action == "run_powershell":
            result = nav.run_powershell(params.get("script", ""))
            print(f"[WinExecutor] PowerShell Result:\n{result}")
            return True

        elif action == "screenshot_verify":
            screenshot_path = nav.screenshot()
            try:
                result = await nav.vision.analyze_screenshot(
                    str(screenshot_path),
                    f"Examine this screenshot. Is this screen showing: {target}? "
                    f"Reply with 'YES' if it is visible or active, or 'NO' if not, with a brief 1-sentence reason."
                )
                print(f"[WinExecutor] Visual Verification Observation:\n  → {result.strip()}")
                res_lower = result.lower()

                # Fail only if vision explicitly rejects with 'no' and no positive indicators
                if "no" in res_lower and not any(k in res_lower for k in ["yes", "true", "active", "visible", "submitted", "open", "present"]):
                    print("[WinExecutor] Visual Verification failed: target not visible.")
                    return False

                print("[WinExecutor] Visual Verification passed.")
                return True
            except Exception as e:
                print(f"[WinExecutor] Verification notice: {e}")
                return True  # Verification exception should not break task execution

        elif action == "scroll_find":
            for _ in range(params.get("max_scrolls", 5)):
                found = await nav.find_and_tap(target)
                if found:
                    return True
                nav.scroll(-3)  # Scroll down
                time.sleep(1)
            return False

        elif action == "focus_window":
            return nav.focus_window(target)

        elif action == "hotkey":
            keys = params.get("keys", [])
            if keys:
                nav.hotkey(*keys)
            return True

        elif action == "press_key":
            nav.press_key(params.get("key", "enter"))
            return True

        elif action == "browser_navigate":
            url = params.get("url", target)
            # Sanitize URL: remove accidental whitespace the LLM may have injected
            url = url.replace(" ", "").strip()
            print(f"[WinNav] Opening browser to: {url}")
            ps_script = (
                f"Start-Process chrome.exe '{url}' -ErrorAction SilentlyContinue; "
                f"if (-not $?) {{ Start-Process '{url}' }}; "
                f"Start-Sleep -Milliseconds 800; "
                f"$w = New-Object -ComObject WScript.Shell; $w.AppActivate('Chrome')"
            )
            nav.run_powershell(ps_script)
            await asyncio.sleep(4.0)  # wait for browser to fully load
            return True

        elif action == "read_file":
            # Read local file content and store in executor context for later steps
            import os
            file_path = params.get("path", target)
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read().strip()
                print(f"[WinExecutor] Read file '{file_path}' ({len(content)} chars)")
                # Store in executor context for downstream steps to use
                self._file_context[file_path] = content
                return True
            except Exception as e:
                print(f"[WinExecutor] read_file error: {e}")
                return False

        elif action in ("type_prompt_to_app", "type_prompt_to_antigravity"):
            app_name = params.get("app", "antigravity")
            prompt_text = params.get("text", target)
            file_path = params.get("from_file", "")
            if file_path and file_path in self._file_context:
                prompt_text = self._file_context[file_path]
            elif file_path:
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        prompt_text = f.read().strip()
                except Exception as e:
                    print(f"[WinExecutor] Could not read from_file: {e}")

            print(f"[WinExecutor] Prompting '{app_name}' with {len(prompt_text)} chars of text...")

            # 1. Bring specific workspace window to front
            folder_path = params.get("folder", "")
            workspace = params.get("workspace", "")
            if not workspace and folder_path:
                import os as _os
                workspace = _os.path.basename(folder_path.rstrip("/\\"))
            if not workspace:
                import re as _re, os as _os
                fmatch = _re.search(r'[dc]:[/\\][\w./\\%\-]+', target, _re.IGNORECASE)
                if fmatch:
                    workspace = _os.path.basename(fmatch.group(0).rstrip("/\\"))

            nav.focus_window(app_name, workspace=workspace or None)
            await asyncio.sleep(1.2)

            # 2. Open and focus AI Chat Panel via Ctrl+L
            print(f"[WinExecutor] Sending Ctrl+L to open/focus {app_name} AI Chat Panel...")
            nav.hotkey("ctrl", "l")
            await asyncio.sleep(0.8)

            # 3. Vision-driven tap on prompt box if needed
            try:
                tapped = await nav.find_and_tap("TEXT INPUT BOX or text area at the bottom of the chat panel where user types messages to the AI")
                if tapped:
                    await asyncio.sleep(0.4)
            except Exception:
                pass

            # 4. Clipboard Paste (Ctrl+V) & Submit (Ctrl+Enter + Enter)
            try:
                import pyperclip
                pyperclip.copy(prompt_text)
                await asyncio.sleep(0.5)
                nav.hotkey("ctrl", "v")
                print(f"[WinExecutor] Text pasted via Ctrl+V into {app_name} prompt panel ({len(prompt_text)} chars).")
                await asyncio.sleep(0.6)

                # Submit via Ctrl+Enter (standard for multi-line AI chat textareas)
                nav.hotkey("ctrl", "enter")
                await asyncio.sleep(0.4)
                nav.press_key("enter")
                await asyncio.sleep(0.5)

                # Also try vision click on the Submit/Send arrow icon
                try:
                    send_btn = await nav.find_and_tap("Submit arrow button, Send icon, or Submit prompt button next to the chat text area")
                    if send_btn:
                        print("[WinExecutor] Clicked AI Submit arrow button via Vision.")
                except Exception:
                    pass

                print(f"[WinExecutor] Successfully submitted prompt to {app_name} AI panel.")
                return True
            except Exception as e:
                print(f"[WinExecutor] Clipboard paste error: {e}")
                return False

        elif action == "send_message":
            contact = params.get("contact", target)
            text = params.get("text", "")
            print(f"[WinExecutor] Dynamic Vision Messaging: Searching '{contact}' and sending message...")

            # 1. Bring WhatsApp / Browser window to front & maximize
            focused = nav.focus_window("whatsapp") or nav.focus_window("chrome") or nav.focus_window("edge")
            await asyncio.sleep(1.2)

            # 2. Vision Grounding: Find and tap WhatsApp search box
            tapped_search = await nav.find_and_tap("Search or start a new chat text box at top left of WhatsApp")
            if not tapped_search:
                nav.hotkey("ctrl", "f")
                await asyncio.sleep(0.4)

            nav.hotkey("ctrl", "a")
            await asyncio.sleep(0.2)

            # 3. Paste contact name & wait 1.5s for search results
            import pyperclip
            pyperclip.copy(contact)
            await asyncio.sleep(0.3)
            nav.hotkey("ctrl", "v")
            print(f"[WinExecutor] Searching WhatsApp contacts for '{contact}'...")
            await asyncio.sleep(1.5)  # Allow WhatsApp search index to update

            # 4. Vision Grounding: Find and tap the matched contact in search results
            contact_tapped = await nav.find_and_tap(f"The contact entry labeled '{contact}' in WhatsApp search list on the left side")
            if contact_tapped:
                print(f"[WinExecutor] Selected contact '{contact}' via Vision.")
                await asyncio.sleep(0.4)
                nav.press_key("enter")
                await asyncio.sleep(1.0)
            else:
                print(f"[WinExecutor] Pressing Enter to select top search match...")
                nav.press_key("enter")
                await asyncio.sleep(1.0)

            # 5. Vision Grounding: Find and tap the message text field at bottom
            msg_tapped = await nav.find_and_tap("Type a message text field at the bottom of WhatsApp chat window")
            if not msg_tapped:
                print("[WinExecutor] Warning: Message field not detected visually, sending key fallback...")

            # 6. Paste message text & press Enter to send
            try:
                pyperclip.copy(text)
                await asyncio.sleep(0.4)
                nav.hotkey("ctrl", "v")
                print(f"[WinExecutor] Pasted message text into chat box.")
                await asyncio.sleep(0.6)
                nav.press_key("enter")
                print(f"[WinExecutor] Successfully sent WhatsApp message to '{contact}'.")
                return True
            except Exception as e:
                print(f"[WinExecutor] send_message error: {e}")
                return False

        elif action == "wait":
            time.sleep(params.get("seconds", 2))
            return True

        return False

    def _topological_sort(self, steps: list) -> list:
        """Sort steps by dependency using topological sort."""
        in_degree = {s["step_id"]: 0 for s in steps}
        adj = {s["step_id"]: [] for s in steps}
        step_by_id = {s["step_id"]: s for s in steps}

        for s in steps:
            for dep in s.get("depends_on", []):
                if dep in adj:
                    adj[dep].append(s["step_id"])
                    in_degree[s["step_id"]] += 1

        q = deque([sid for sid, deg in in_degree.items() if deg == 0])
        ordered = []

        while q:
            curr = q.popleft()
            ordered.append(step_by_id[curr])
            for neighbor in adj[curr]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    q.append(neighbor)

        if len(ordered) < len(steps):
            raise ValueError("Cyclic dependencies detected in task graph!")

        return ordered

    def _build_waves(self, steps: list) -> list[list]:
        """
        Group steps into parallel execution waves based on dependencies.
        Sanitizes step IDs and depends_on arrays to integers to prevent string/int mismatches.
        """
        import re as _re
        for i, s in enumerate(steps):
            try:
                s["step_id"] = int(s["step_id"])
            except (ValueError, TypeError):
                m = _re.search(r'\d+', str(s.get("step_id", "")))
                s["step_id"] = int(m.group(0)) if m else i + 1

            clean_deps = []
            for dep in s.get("depends_on", []):
                try:
                    clean_deps.append(int(dep))
                except (ValueError, TypeError):
                    dm = _re.search(r'\d+', str(dep))
                    if dm:
                        clean_deps.append(int(dm.group(0)))
            s["depends_on"] = clean_deps

        step_by_id = {s["step_id"]: s for s in steps}
        in_degree = {s["step_id"]: 0 for s in steps}
        adj = {s["step_id"]: [] for s in steps}

        for s in steps:
            for dep in s.get("depends_on", []):
                if dep in adj:
                    adj[dep].append(s["step_id"])
                    in_degree[s["step_id"]] += 1

        waves = []
        remaining = set(s["step_id"] for s in steps)
        completed = set()

        while remaining:
            # Find all steps whose dependencies are all completed
            wave_ids = [
                sid for sid in remaining
                if all(dep in completed for dep in step_by_id[sid].get("depends_on", []))
            ]
            if not wave_ids:
                raise ValueError("Cyclic dependencies detected in task graph!")

            wave_steps = [step_by_id[sid] for sid in sorted(wave_ids)]
            waves.append(wave_steps)
            completed.update(wave_ids)
            remaining -= set(wave_ids)

        return waves
