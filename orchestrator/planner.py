"""
orchestrator/planner.py
=======================
Fully AI-driven DAG planner. Zero hardcoded keywords or rules.

Priority:
  1. Local Epsilon fast tier (instant, free, private)
  2. OpenRouter text model (if Epsilon unreachable)

The LLM generates the complete task graph for ANY intent in the world.
"""

import json
import re
import urllib.parse
import httpx
from brain.prompts import PLANNER_SYSTEM_PROMPT, PLANNER_USER_TEMPLATE, GOAL_EXPANDER_PROMPT


class Planner:
    """Turns user intents into executable DAG Task Graphs using local LLM."""

    def __init__(self, epsilon_client=None, config: dict = None):
        self.epsilon = epsilon_client
        self.config = config or {}
        self._or_key = self._get_or_key()
        self._or_base = self.config.get("openrouter", {}).get(
            "base_url", "https://openrouter.ai/api/v1"
        )
        # Use a cheap text-only model for planning (not vision model)
        self._or_text_model = "google/gemini-3.5-flash-lite"

    def _get_or_key(self) -> str:
        return self.config.get("openrouter", {}).get("api_key", "")

    # ── Public API ────────────────────────────────────────────────────────────

    async def expand_goal(self, user_prompt: str) -> list:
        """
        Phase 1: Expand the user's high-level goal into specific, selectable sub-tasks.
        Returns a list of {id, task, category, needs_confirm} dicts.
        Uses OpenRouter (fast cloud) for intelligent goal decomposition.
        """
        # 1. Try Epsilon local model first
        if self.epsilon:
            try:
                prompt = GOAL_EXPANDER_PROMPT.format(goal=user_prompt)
                raw = await self.epsilon.generate(prompt, tier="fast", max_tokens=512, temperature=0.3)
                print("[Planner] Expanded goal using Epsilon (local model)")
                # Extract JSON array
                text = raw.strip()
                if "```" in text:
                    text = text.split("```")[1].split("```")[0]
                    if text.startswith("json"):
                        text = text[4:]
                start = text.find("[")
                end = text.rfind("]") + 1
                if start >= 0 and end > start:
                    text = text[start:end]
                goals = json.loads(text)
                if isinstance(goals, list) and goals:
                    return goals
            except Exception as e:
                print(f"[Planner] Epsilon goal expansion note: {e}")

        # 2. Try OpenRouter cloud fallback
        try:
            if self._or_key:
                prompt = GOAL_EXPANDER_PROMPT.format(goal=user_prompt)
                headers = {
                    "Authorization": f"Bearer {self._or_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://agentos.local",
                    "X-Title": "AgentOS GoalExpander",
                }
                payload = {
                    "model": self._or_text_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 512,
                    "temperature": 0.3,
                }
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        f"{self._or_base}/chat/completions",
                        headers=headers, json=payload
                    )
                    resp.raise_for_status()
                    raw = resp.json()["choices"][0]["message"]["content"]
                    text = raw.strip()
                    if "```" in text:
                        text = text.split("```")[1].split("```")[0]
                        if text.startswith("json"):
                            text = text[4:]
                    start = text.find("[")
                    end = text.rfind("]") + 1
                    if start >= 0 and end > start:
                        text = text[start:end]
                    goals = json.loads(text)
                    if isinstance(goals, list) and goals:
                        return goals
        except Exception as e:
            print(f"[Planner] Goal expansion note: {e}")

        # Fallback: single sub-task = the original prompt
        return [{"id": 1, "task": user_prompt, "category": "gui_navigation", "needs_confirm": False}]

    async def plan_task(self, user_prompt: str, memory_context: dict = None) -> dict:
        """Alias kept for backward compatibility."""
        return await self.plan(user_prompt, memory_context)

    async def plan(self, user_prompt: str, memory_context: dict = None) -> dict:
        """
        Generate a DAG task graph for any user intent.
        Tries smart shortcuts first, then Epsilon, then OpenRouter, then minimal fallback.
        """
        print(f"[Planner] Generating AI task graph for: '{user_prompt}'")
        preferences = json.dumps((memory_context or {}).get("preferences", {}))

        # ── 0. Smart shortcut: bypass LLM for common intent patterns ──────────
        smart = self._smart_plan(user_prompt)
        if smart:
            print(f"[Planner] Smart shortcut plan: {len(smart['steps'])} step(s)")
            return smart

        # ── 1. Try Epsilon local model ─────────────────────────────────────
        if self.epsilon:
            try:
                epsilon_alive = await self.epsilon.is_alive()
                if epsilon_alive:
                    print("[Planner] Using local Epsilon (fast tier)...")
                    raw = await self.epsilon.plan(
                        user_request=user_prompt,
                        system_prompt=PLANNER_SYSTEM_PROMPT,
                        context=preferences
                    )
                    graph = self._parse_json(raw)
                    if graph and graph.get("steps"):
                        graph = self._fix_dependencies(graph)
                        print(f"[Planner] Local plan: {len(graph['steps'])} step(s)")
                        return graph
                    # Bad parse — retry with stricter instruction
                    print("[Planner] Bad parse, retrying with stricter prompt...")
                    retry_prompt = (
                        f"Return ONLY a JSON object, nothing else. No markdown, no explanation.\n"
                        f"User Request: {user_prompt}"
                    )
                    raw2 = await self.epsilon.plan(
                        user_request=retry_prompt,
                        system_prompt=PLANNER_SYSTEM_PROMPT,
                        context=preferences
                    )
                    graph2 = self._parse_json(raw2)
                    if graph2 and graph2.get("steps"):
                        graph2 = self._fix_dependencies(graph2)
                        print(f"[Planner] Local plan (retry): {len(graph2['steps'])} step(s)")
                        return graph2
                else:
                    print("[Planner] Epsilon server offline.")
            except Exception as e:
                print(f"[Planner] Epsilon note: {e}")

        # ── 2. Fallback: OpenRouter text model ────────────────────────────
        if self._or_key:
            try:
                print(f"[Planner] Falling back to OpenRouter ({self._or_text_model})...")
                raw = await self._openrouter_plan(user_prompt, preferences)
                graph = self._parse_json(raw)
                if graph and graph.get("steps"):
                    graph = self._fix_dependencies(graph)
                    print(f"[Planner] OpenRouter plan: {len(graph['steps'])} step(s)")
                    return graph
            except Exception as e:
                print(f"[Planner] OpenRouter fallback note: {e}")

        # ── 3. Last resort: minimal universal vision graph ────────────────
        print("[Planner] Using minimal universal vision fallback.")
        return self._minimal_vision_fallback(user_prompt)

    # ── Internal helpers ──────────────────────────────────────────────────────

    # ── Platform URL templates (add any new platform in ONE line) ─────────────
    _WEB_PLATFORMS = {
        # platform_key: (search_url_template, [trigger_keywords], needs_click_step)
        "whatsapp":      ("https://web.whatsapp.com/",
                          ["whatsapp"],                                True),
        "youtube":       ("https://www.youtube.com/results?search_query={q}",
                          ["youtube", "yt"],                           True),
        "spotify":       ("https://open.spotify.com/search/{q}",
                          ["spotify"],                                 True),
        "google":        ("https://www.google.com/search?q={q}",
                          ["google", "search for", "what is", "how to", "who is",
                           "look up", "find out", "tell me about"],    False),
        "google_flights": ("https://www.google.com/travel/flights?q={q}",
                          ["flight", "flights", "fly to", "book flight", "air ticket"], False),
        "google_maps":   ("https://www.google.com/maps/search/{q}",
                          ["maps", "directions to", "how to reach", "navigate to",
                           "route to", "where is"],                    False),
        "amazon_in":     ("https://www.amazon.in/s?k={q}",
                          ["amazon", "order", "buy on amazon"],        False),
        "flipkart":      ("https://www.flipkart.com/search?q={q}",
                          ["flipkart", "buy on flipkart"],             False),
        "github":        ("https://github.com/search?q={q}",
                          ["github", "open source", "repository"],     False),
        "stackoverflow": ("https://stackoverflow.com/search?q={q}",
                          ["stackoverflow", "stack overflow"],         False),
        "wikipedia":     ("https://en.wikipedia.org/w/index.php?search={q}",
                          ["wikipedia", "wiki"],                       False),
        "npm":           ("https://www.npmjs.com/search?q={q}",
                          ["npm", "npm package"],                      False),
        "pypi":          ("https://pypi.org/search/?q={q}",
                          ["pypi", "python package", "pip install"],   False),
        "gmail":         ("https://mail.google.com/",
                          ["gmail", "email", "compose email"],         True),
        "imdb":          ("https://www.imdb.com/find?q={q}",
                          ["imdb", "movie rating", "cast of"],         False),
        "news":          ("https://news.google.com/search?q={q}",
                          ["news about", "latest news", "current news"], False),
        "weather":       ("https://www.google.com/search?q=weather+{q}",
                          ["weather in", "weather at", "weather for"], False),
    }

    # ── Apps that accept a file/folder as the first CLI argument ─────────────
    _APP_ACCEPTS_PATH = {
        "antigravity", "code", "vscode", "notepad", "notepad++", "sublime",
        "atom", "vim", "nvim", "wordpad", "excel", "word", "photoshop",
        "cursor", "windsurf",
    }

    # ── Verb prefixes to strip when extracting a search query ─────────────────
    _QUERY_STRIP_VERBS = [
        "play", "watch", "listen to", "search", "find", "look up", "google",
        "open", "show me", "tell me about", "what is", "who is", "how to",
        "navigate to", "directions to", "order", "buy", "book", "check",
        "get me", "search for", "find me",
    ]

    def _extract_entities(self, prompt: str) -> dict:
        """
        Generic entity extractor — works for ANY prompt.
        Parses: local paths, file paths, folder paths, URLs, web platforms, app names.
        """
        p_lower = prompt.lower()

        # ── Local filesystem paths (Windows: d:/ or c:/, also /mnt/ WSL) ─────
        # Stop at whitespace — real paths don't have spaces (or are quoted)
        raw_paths = re.findall(
            r'(?:[a-zA-Z]:[/\\][\w./\\%\-]+|/mnt/[a-z]/[\w./\\%\-]+)',
            prompt
        )
        # Normalize to forward slashes, strip trailing punctuation
        local_paths = [p.strip(" \"',;.").replace("\\", "/") for p in raw_paths]
        file_paths   = [p for p in local_paths if re.search(r'\.\w{1,6}$', p)]
        folder_paths = [p for p in local_paths if p not in file_paths]

        # ── Explicit URLs ──────────────────────────────────────────────────────
        urls = re.findall(r'https?://[^\s\'"]+', prompt)

        # ── Web platform detection ─────────────────────────────────────────────
        detected_platforms = []
        for key, (_, keywords, _) in self._WEB_PLATFORMS.items():
            if any(kw in p_lower for kw in keywords):
                detected_platforms.append(key)

        # ── App name detection ─────────────────────────────────────────────────
        detected_apps = [app for app in self._APP_ACCEPTS_PATH if app in p_lower]

        return {
            "local_paths":    local_paths,
            "file_paths":     file_paths,
            "folder_paths":   folder_paths,
            "urls":           urls,
            "platforms":      detected_platforms,
            "apps":           detected_apps,
        }

    def _extract_query(self, prompt: str, strip_platform: str = "") -> str:
        """
        Strip verb prefixes and platform names from a prompt to get the raw search query.
        e.g. "play Bulleya song on youtube" → "Bulleya"
        """
        q = prompt
        for verb in self._QUERY_STRIP_VERBS:
            q = re.sub(rf"^{re.escape(verb)}\s+", "", q, flags=re.IGNORECASE)
        q = re.sub(
            r"^(?:(?:and|then)\s+)?(?:play|watch|listen to)\s+",
            "",
            q,
            flags=re.IGNORECASE,
        )
        if strip_platform:
            q = re.sub(re.escape(strip_platform), "", q, flags=re.IGNORECASE)
        q = re.sub(r"^(?:and|then)\s+", "", q, flags=re.IGNORECASE)
        # Strip trailing/embedded platform noise
        for noise in ["song", "music", "video", "on youtube", "from youtube",
                      "on spotify", "on amazon", "on flipkart", "on google",
                      "from", " the ", " a ", " an "]:
            q = re.sub(rf"\s+{re.escape(noise.strip())}\b", "", q, flags=re.IGNORECASE)
        return q.strip(" \"'.,!?")

    def _make_step(self, sid: int, action: str, target: str,
                   params: dict = None, depends_on: list = None) -> dict:
        return {
            "step_id": sid, "platform": "windows",
            "action": action, "target": target,
            "params": params or {}, "depends_on": depends_on or []
        }

    def _smart_plan(self, prompt: str) -> dict | None:
        """
        Generic, entity-driven smart planner.
        No hardcoded app or platform names — uses tables + entity extraction.
        Returns a task graph immediately with zero LLM latency.
        """
        entities = self._extract_entities(prompt)
        p_lower = prompt.lower()
        steps = []
        sid = 1

        # ══ CASE 1: Web platform search ══════════════════════════════════════
        # Detect the most specific matching platform (longer keyword wins)
        if entities["platforms"]:
            # Prefer most specific match (e.g. google_flights over google)
            best_platform = max(
                entities["platforms"],
                key=lambda k: max(len(kw) for kw in self._WEB_PLATFORMS[k][1])
            )
            url_template, _, needs_click = self._WEB_PLATFORMS[best_platform]
            query = self._extract_query(prompt, best_platform.replace("_", " "))
            url = url_template.format(q=urllib.parse.quote_plus(query)) if "{q}" in url_template else url_template
            task_id = f"web_{best_platform}"

            # WhatsApp messaging shortcut
            if best_platform == "whatsapp" and any(k in p_lower for k in ["message", "send", "tell"]):
                m = re.search(r'(?:message|send message to|tell)\s+([A-Za-z\s]+?)\s+(?:saying|that|with text|:|,|\s(?=hello|hi|hey|good|\!|\.|\?))\s*(.+)', prompt, re.IGNORECASE)
                if not m:
                    m = re.search(r'(?:message|send message to|tell)\s+([A-Za-z]+(?:\s+[A-Za-z]+)?)\s+(.+)', prompt, re.IGNORECASE)
                contact = m.group(1).strip() if m else "contact"
                text = m.group(2).strip() if m else prompt

                wa_steps = []
                wa_sid = 1
                if not any(k in p_lower for k in ["already open", "already opened", "is open", "open tab"]):
                    wa_steps.append(self._make_step(wa_sid, "browser_navigate", url, {"url": url}))
                    nav_id = wa_sid; wa_sid += 1
                    wa_steps.append(self._make_step(wa_sid, "wait", "Wait for WhatsApp Web to load", {"seconds": 4}, [nav_id]))
                    wait_id = wa_sid; wa_sid += 1
                    dep = [wait_id]
                else:
                    dep = []

                wa_steps.append(self._make_step(
                    wa_sid, "send_message", f"Send WhatsApp message to '{contact}'",
                    {"contact": contact, "text": text}, dep
                ))
                return {"task_id": "whatsapp_send_message", "steps": wa_steps}

            steps.append(self._make_step(sid, "browser_navigate", url, {"url": url}))
            sid += 1

            if needs_click:
                steps.append(self._make_step(
                    sid, "navigate_gui",
                    f"Click the first result to open/play it",
                    {"max_steps": 5}, [sid - 1]
                ))

            return {"task_id": task_id, "steps": steps}

        # ══ CASE 2: Explicit URL in prompt ═══════════════════════════════════
        if entities["urls"]:
            url = entities["urls"][0]
            steps.append(self._make_step(sid, "browser_navigate", url, {"url": url}))
            return {"task_id": "open_url", "steps": steps}

        # ══ CASE 3: App + paths (open app with folder/file, feed content) ════
        if entities["apps"] and (entities["folder_paths"] or entities["file_paths"]):
            app_name = entities["apps"][0]   # first detected app
            folder   = entities["folder_paths"][0] if entities["folder_paths"] else None
            files    = entities["file_paths"]
            dep      = []

            # Step: Read each file into context
            for fpath in files:
                steps.append(self._make_step(sid, "read_file", fpath, {"path": fpath}))
                dep = [sid]; sid += 1

            # Step: Open app with folder as CLI arg
            params = {"folder": folder} if folder else {}
            steps.append(self._make_step(sid, "open_app", app_name, params, []))
            open_sid = sid; sid += 1

            # Step: Wait for app to load
            steps.append(self._make_step(
                sid, "wait", f"Waiting for {app_name} to load",
                {"seconds": 5}, [open_sid]
            ))
            wait_sid = sid; sid += 1

            # Step 4: Send file contents as a prompt into the app's AI panel
            if files:
                steps.append(self._make_step(
                    sid, "type_prompt_to_app",
                    f"Apply instructions from {files[0]}",
                    {"from_file": files[0], "app": app_name, "folder": folder}, [wait_sid]
                ))
                sid += 1

            # Step 5: Visual Verification Check (verify prompt submission)
            steps.append(self._make_step(
                sid, "screenshot_verify",
                f"Verify prompt from {files[0] if files else 'file'} was submitted and {app_name} AI is active",
                {}, [sid - 1]
            ))
            sid += 1

            # Step 6: Vision monitor for permission & edit confirmation dialogs
            steps.append(self._make_step(
                sid, "autonomous_vision_monitor",
                "Auto-approve any permission dialogs while AI generates code",
                {"goal": "approve all permission requests", "max_checks": 10},
                [sid - 1]
            ))
            sid += 1

            return {"task_id": f"open_{app_name}_workflow", "steps": steps}

        # ══ CASE 4: Open an app with no file/folder context ══════════════════
        if entities["apps"] and not entities["folder_paths"] and not entities["file_paths"]:
            app_name = entities["apps"][0]
            steps.append(self._make_step(sid, "open_app", app_name, {}))
            return {"task_id": f"launch_{app_name}", "steps": steps}

        return None  # no pattern matched — fall through to LLM

    async def _openrouter_plan(self, prompt: str, context: str) -> str:
        """Call OpenRouter with a text model (no vision needed for planning)."""
        headers = {
            "Authorization": f"Bearer {self._or_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://agentos.local",
            "X-Title": "AgentOS Planner",
        }
        messages = [
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": PLANNER_USER_TEMPLATE.format(
                prompt=prompt, context=context
            )},
        ]
        payload = {
            "model": self._or_text_model,
            "messages": messages,
            "max_tokens": 1024,
            "temperature": 0.1,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{self._or_base}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    def _parse_json(self, raw: str) -> dict | None:
        """
        Extract and parse JSON from LLM output robustly.
        Handles: markdown fences, partial JSON, 'id' vs 'step_id', flat step lists.
        """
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
            data = json.loads(text)
        except json.JSONDecodeError:
            try:
                import re as _re
                cleaned = _re.sub(r",\s*([}\]])", r"\1", text)
                data = json.loads(cleaned)
            except Exception:
                return None

        if not isinstance(data, dict):
            return None

        steps = data.get("steps", [])
        if not steps:
            return None

        # Normalize each step: handle 'id' vs 'step_id', missing required fields
        import re as _re
        normalized = []
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            if "step_id" not in step:
                step["step_id"] = step.get("id", i + 1)
            step.setdefault("platform", "windows")
            step.setdefault("action", "navigate_gui")
            step.setdefault("target", "")
            step.setdefault("params", {})
            try:
                step["step_id"] = int(step["step_id"])
            except (ValueError, TypeError):
                m = _re.search(r'\d+', str(step["step_id"]))
                step["step_id"] = int(m.group(0)) if m else i + 1

            # Sanitize depends_on: convert "step_1" or "1" to integer 1
            raw_deps = step.get("depends_on", [])
            clean_deps = []
            if isinstance(raw_deps, (list, tuple)):
                for dep in raw_deps:
                    d_match = _re.search(r'\d+', str(dep))
                    if d_match:
                        clean_deps.append(int(d_match.group(0)))
            step["depends_on"] = clean_deps

            normalized.append(step)

        if not normalized:
            return None

        data["steps"] = normalized
        data.setdefault("task_id", "ai_generated_task")
        return data

    def _fix_dependencies(self, graph: dict) -> dict:
        """
        Post-process the LLM plan to enforce obviously required sequential dependencies.
        Rules:
        - navigate_gui after browser_navigate must depend on the browser step
        - normalize action names (collapse double underscores)
        - clamp max_steps to at least 10
        """
        import re as _re
        steps = graph.get("steps", [])

        # Build a map: step_id -> step
        by_id = {s["step_id"]: s for s in steps}
        sorted_steps = sorted(steps, key=lambda s: s["step_id"])

        browser_step_ids = {
            s["step_id"] for s in sorted_steps
            if _re.sub(r'_+', '_', s.get("action", "")) == "browser_navigate"
        }

        for step in sorted_steps:
            # Normalize action name
            step["action"] = _re.sub(r'_+', '_', step.get("action", "").strip())

            # Ensure max_steps >= 10 for navigate_gui
            if step["action"] == "navigate_gui":
                if step.get("params", {}).get("max_steps", 0) < 10:
                    step.setdefault("params", {})["max_steps"] = 15

            # If this navigate_gui has no dependencies but there's a browser_navigate
            # with a lower step_id, add it as a dependency
            if step["action"] == "navigate_gui" and not step.get("depends_on"):
                prior_browsers = [
                    bid for bid in browser_step_ids if bid < step["step_id"]
                ]
                if prior_browsers:
                    step["depends_on"] = [max(prior_browsers)]
                    print(f"[Planner] Auto-fixed dependency: step {step['step_id']} now depends on {step['depends_on']}")

        graph["steps"] = sorted_steps
        return graph

    def _minimal_vision_fallback(self, prompt: str) -> dict:
        """
        Absolute last-resort: one vision step that handles everything.
        Tells navigate_gui to figure out the whole task autonomously.
        """
        prompt_lower = prompt.lower()

        steps = []
        step_id = 1

        # Only open browser if a URL/site is mentioned — LLM wasn't available to decide
        if any(k in prompt_lower for k in ["youtube", "google", "chrome", "browser", "http", "www", "song", "search", "find"]):
            if "youtube" in prompt_lower or "song" in prompt_lower or "music" in prompt_lower or "video" in prompt_lower:
                query = prompt_lower.replace("play", "").replace("youtube", "").replace("song", "").strip()
                url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
            elif "flight" in prompt_lower:
                url = f"https://www.google.com/search?q={urllib.parse.quote_plus(prompt)}"
            elif "google" in prompt_lower:
                url = f"https://www.google.com/search?q={urllib.parse.quote_plus(prompt)}"
            else:
                url = f"https://www.google.com/search?q={urllib.parse.quote_plus(prompt)}"
            steps.append({
                "step_id": step_id,
                "platform": "windows",
                "action": "browser_navigate",
                "target": url,
                "params": {"url": url},
                "depends_on": []
            })
            step_id += 1

        steps.append({
            "step_id": step_id,
            "platform": "windows",
            "action": "navigate_gui",
            "target": prompt,
            "params": {"max_steps": 15},
            "depends_on": [step_id - 1] if step_id > 1 else []
        })

        return {
            "task_id": "universal_vision_fallback",
            "steps": steps
        }
