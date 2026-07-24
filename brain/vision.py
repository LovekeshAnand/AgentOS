"""
brain/vision.py
===============
Vision client for screenshot analysis and coordinate mapping.
Uses the local Epsilon llama-server multimodal endpoint by default. OpenRouter
is an optional, explicitly enabled fallback for machines without local vision.
"""

import os
import json
import base64
import time
import httpx
from pathlib import Path

try:
    from engine.local_vlm import LocalVLM
except ImportError:
    LocalVLM = None

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None
    ImageDraw = None
    ImageFont = None


DEFAULT_VISION_MODEL = "openrouter/free"
FALLBACK_MODELS = [
    "nvidia/nemotron-nano-12b-v2-vl:free",
]

GRID_OVERLAY_DIR = "d:/AgentOS/tmp/vision"


class VisionClient:
    """Local-first vision client with optional cloud fallback."""

    def __init__(self, config: dict = None):
        config = config or {}
        or_config = config.get("openrouter", config)
        local_config = config.get("local_vision", {})
        self.local_enabled = local_config.get("enabled", True)
        self.local_provider = local_config.get("provider", "epsilon").lower()
        self.local_url = local_config.get("base_url", "http://127.0.0.1:8088/v1")
        self.local_model = local_config.get("model", "agentos-vision")
        self.allow_cloud_fallback = local_config.get("allow_cloud_fallback", False)
        self.local_vlm = None
        if self.local_enabled and self.local_provider == "ollama" and LocalVLM:
            self.local_vlm = LocalVLM(
                base_url=self.local_url,
                model=self.local_model,
            )
        self.api_key = or_config.get("api_key") or os.environ.get("OPENROUTER_API_KEY", "")
        self.base_url = or_config.get("base_url", "https://openrouter.ai/api/v1")
        self.primary_model = or_config.get("vision_model", DEFAULT_VISION_MODEL)
        self.fallback_models = or_config.get("fallback_models", FALLBACK_MODELS)
        self._all_models = [self.primary_model] + self.fallback_models

        os.makedirs(GRID_OVERLAY_DIR, exist_ok=True)

    async def _analyze_local(self, image_path: str, instruction: str):
        """Analyze an image with the configured local multimodal model."""
        if self.local_provider == "epsilon":
            return await self._call_epsilon_vision(image_path, instruction)
        if not self.local_vlm:
            return None
        if not await self.local_vlm.check_availability():
            return None
        result = await self.local_vlm.analyze_image(image_path, instruction)
        if result.source == "ollama" and result.text:
            print(f"[Vision] Local model {self.local_model} returned a response")
            return result.text
        return None

    async def _call_epsilon_vision(self, image_path: str, instruction: str) -> str:
        """Call Epsilon's local llama-server OpenAI-compatible vision endpoint."""
        image_b64 = self._encode_image(image_path)
        ext = Path(image_path).suffix.lower()
        media_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(ext, "image/png")
        payload = {
            "model": self.local_model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {
                        "url": f"data:{media_type};base64,{image_b64}"
                    }},
                    {"type": "text", "text": instruction},
                ],
            }],
            "max_tokens": 512,
            "temperature": 0.1,
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{self.local_url.rstrip('/')}/chat/completions",
                json=payload,
            )
            if response.status_code != 200:
                detail = response.text[:500]
                raise RuntimeError(
                    f"Epsilon vision endpoint returned HTTP {response.status_code}: {detail}. "
                    "Check that Epsilon is running a multimodal GGUF with its mmproj file."
                )
            data = response.json()
            choices = data.get("choices", [])
            if not choices:
                raise RuntimeError("Epsilon vision returned no choices")
            result = choices[0].get("message", {}).get("content", "")
            if not result:
                raise RuntimeError(
                    "Epsilon returned an empty vision response; the loaded GGUF may be text-only"
                )
            print(f"[Vision] Epsilon local model {self.local_model} returned a response")
            return result

    def _resolve_api_key(self) -> str:
        """Resolve API key - check if it's a credential reference or direct value."""
        key = self.api_key
        if key.startswith("credential_key:"):
            # Will be resolved by the credentials manager at call time
            # For now, check environment variable as fallback
            env_key = os.environ.get("OPENROUTER_API_KEY", "")
            if env_key:
                return env_key
            raise ValueError(
                "OpenRouter API key not found. Set OPENROUTER_API_KEY env var "
                "or store it in the credential vault."
            )
        return key

    def _encode_image(self, image_path: str) -> str:
        """Read image file and return base64-encoded string."""
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")

    def _get_image_size(self, image_path: str) -> tuple:
        """Get image dimensions."""
        if Image:
            with Image.open(image_path) as img:
                return img.size  # (width, height)
        # Fallback: try to read PNG header
        with open(image_path, "rb") as f:
            data = f.read(32)
            if data[:8] == b'\x89PNG\r\n\x1a\n':
                w = int.from_bytes(data[16:20], 'big')
                h = int.from_bytes(data[20:24], 'big')
                return (w, h)
        return (1080, 1920)  # default phone resolution

    def _add_grid_overlay(self, image_path: str, grid_size: int = 10) -> str:
        """
        Overlay a labeled grid on the screenshot to improve coordinate accuracy.
        The vision model can reference grid cells (e.g., "row 3, col 7") instead
        of guessing pixel positions.
        Returns path to the overlaid image.
        """
        if not Image or not ImageDraw:
            print("[Vision] PIL not available, skipping grid overlay")
            return image_path

        img = Image.open(image_path).convert("RGB")
        draw = ImageDraw.Draw(img)
        w, h = img.size
        cell_w = w / grid_size
        cell_h = h / grid_size

        # Draw grid lines
        for i in range(1, grid_size):
            # Vertical lines
            x = int(i * cell_w)
            draw.line([(x, 0), (x, h)], fill=(255, 0, 0, 128), width=2)
            # Horizontal lines
            y = int(i * cell_h)
            draw.line([(0, y), (w, y)], fill=(255, 0, 0, 128), width=2)

        # Label each cell with row,col
        try:
            font = ImageFont.truetype("arial.ttf", max(12, min(w, h) // 60))
        except Exception:
            font = ImageFont.load_default()

        for row in range(grid_size):
            for col in range(grid_size):
                cx = int((col + 0.5) * cell_w)
                cy = int((row + 0.5) * cell_h)
                label = f"{row},{col}"
                # Draw label background
                bbox = font.getbbox(label) if hasattr(font, 'getbbox') else (0, 0, 20, 12)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                draw.rectangle(
                    [cx - tw//2 - 2, cy - th//2 - 2, cx + tw//2 + 2, cy + th//2 + 2],
                    fill=(0, 0, 0, 180)
                )
                draw.text((cx - tw//2, cy - th//2), label, fill=(255, 255, 0), font=font)

        overlay_path = os.path.join(GRID_OVERLAY_DIR, "grid_overlay.png")
        img.save(overlay_path, "PNG")
        return overlay_path

    def _grid_to_pixels(self, grid_row: float, grid_col: float,
                        width: int, height: int, grid_size: int = 10) -> tuple:
        """Convert grid cell coordinates to pixel coordinates."""
        x = int(((grid_col + 0.5) / grid_size) * width)
        y = int(((grid_row + 0.5) / grid_size) * height)
        return (x, y)

    async def _call_vision_api(self, image_path: str, instruction: str,
                                model: str = None, max_tokens: int = 512) -> str:
        """Call OpenRouter vision API with a single image + text instruction."""
        api_key = self._resolve_api_key()
        model = model or self.primary_model

        image_b64 = self._encode_image(image_path)

        # Determine media type
        ext = Path(image_path).suffix.lower()
        media_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(ext, "image/png")

        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{media_type};base64,{image_b64}"
                        }
                    },
                    {
                        "type": "text",
                        "text": instruction
                    }
                ]
            }
        ]

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://agentos.local",
            "X-Title": "AgentOS Vision",
        }

        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )

            if resp.status_code == 429:
                # Rate limited — return None to trigger fallback
                print(f"[Vision] Rate limited on {model}")
                return None

            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    async def analyze_screenshot(self, image_path: str, instruction: str) -> str:
        """
        Send a screenshot to the vision model with an instruction.
        Tries models in fallback chain if primary fails.
        Returns the raw text response from the model.
        """
        # Add grid overlay for better coordinate accuracy
        overlay_path = self._add_grid_overlay(image_path)
        width, height = self._get_image_size(image_path)

        full_instruction = (
            f"You are a screen automation assistant analyzing a screenshot. "
            f"The screenshot has a red 10x10 grid overlay with labels 'row,col' "
            f"(e.g., '3,7' means row 3, column 7, counting from top-left starting at 0). "
            f"The original image is {width}x{height} pixels.\n\n"
            f"Task: {instruction}\n\n"
            f"Be precise and specific in your response."
        )

        try:
            local_result = await self._analyze_local(overlay_path, full_instruction)
            if local_result is not None:
                return local_result
        except Exception as e:
            print(f"[Vision] Local model failed: {e}")

        if not self.allow_cloud_fallback:
            return json.dumps({
                "action": "error",
                "reason": (
                    "Epsilon local vision unavailable. Start Epsilon with a multimodal GGUF "
                    "and mmproj file; cloud fallback is disabled"
                ),
                "reached": False,
            })

        for model in self._all_models:
            try:
                print(f"[Vision] Querying {model}...")
                result = await self._call_vision_api(overlay_path, full_instruction, model=model)
                if result is not None:
                    print(f"[Vision] Got response from {model} ({len(result)} chars)")
                    return result
            except Exception as e:
                print(f"[Vision] {model} rate limited or failed: {e}")
                self._cloud_rate_limited = True
                break

        # Do not invent a click when all vision providers fail.
        return json.dumps({
            "action": "error",
            "reason": "All configured vision providers failed",
            "reached": False,
        })

    async def find_element_coordinates(self, image_path: str,
                                        element_description: str) -> dict:
        """
        Find the coordinates of a UI element in a screenshot.
        Returns: {"found": bool, "x": int, "y": int, "confidence": float, "element": str}
        """
        width, height = self._get_image_size(image_path)

        # Local multimodal grounding through Epsilon.
        if self.local_provider == "epsilon":
            try:
                instruction = (
                    f'Find the UI element "{element_description}". Return ONLY JSON: '
                    '{"found": true, "x": 0, "y": 0, "confidence": 0.0, "element": "..."}. '
                    "Coordinates must be pixels in the original screenshot. Return found false if absent."
                )
                result = await self._call_epsilon_vision(image_path, instruction)
                json_text = result.strip().replace("```json", "").replace("```", "").strip()
                data = json.loads(json_text)
                if data.get("found"):
                    px = int(data.get("x", width // 2))
                    py = min(int(data.get("y", height // 2)), height - 85)
                    return {
                        "found": True,
                        "x": px,
                        "y": py,
                        "confidence": data.get("confidence", 0.8),
                        "element": data.get("element", element_description),
                    }
            except Exception as e:
                print(f"[Vision] Epsilon coordinate detection failed: {e}")
        elif self.local_vlm:
            try:
                if await self.local_vlm.check_availability():
                    local_result = await self.local_vlm.find_element(image_path, element_description)
                    if local_result and local_result.get("found", True):
                        px = int(local_result.get("x", width // 2))
                        py = min(int(local_result.get("y", height // 2)), height - 85)
                        return {
                            "found": True,
                            "x": px,
                            "y": py,
                            "confidence": local_result.get("confidence", 0.8),
                            "element": local_result.get("label", element_description),
                        }
            except Exception as e:
                print(f"[Vision] Local coordinate detection failed: {e}")

        # 3. Optional cloud Vision API call.
        if self.allow_cloud_fallback and not getattr(self, "_cloud_rate_limited", False):
            overlay_path = self._add_grid_overlay(image_path)
            instruction = (
                f"Carefully inspect the screenshot to locate this UI element: \"{element_description}\"\n\n"
                f"The image resolution is {width}x{height} pixels.\n"
                f"Determine the exact percentage coordinates (x_pct 0-100 from left, y_pct 0-100 from top) where the target UI element is visually centered.\n"
                f"Return ONLY a JSON object:\n"
                f'{{"found": true, "x_pct": <INTEGER 0-100>, "y_pct": <INTEGER 0-100>, '
                f'"element": "matched element description", "confidence": <FLOAT 0-1>}}\n'
                f'If the element is not present on screen, return: {{"found": false}}'
            )

            for model in self._all_models:
                try:
                    result = await self._call_vision_api(overlay_path, instruction, model=model)
                    if result is None:
                        continue
                    if "Rate limit" in str(result):
                        self._cloud_rate_limited = True
                        break

                    # Parse JSON from response
                    json_text = result.strip()
                    if json_text.startswith("```"):
                        json_text = json_text.split("\n", 1)[1] if "\n" in json_text else json_text[3:]
                    if json_text.endswith("```"):
                        json_text = json_text[:-3]
                    json_text = json_text.strip()

                    data = json.loads(json_text)
                    if data.get("found"):
                        if "x_pct" in data and "y_pct" in data:
                            px = int(data["x_pct"] / 100.0 * width)
                            py = int(data["y_pct"] / 100.0 * height)
                        elif "grid_row" in data and "grid_col" in data:
                            px, py = self._grid_to_pixels(data["grid_row"], data["grid_col"], width, height)
                        else:
                            continue

                        # Safety clamp: Never click inside Windows Taskbar (y > height - 70)
                        py = min(py, height - 85)

                        return {
                            "found": True,
                            "x": px,
                            "y": py,
                            "confidence": data.get("confidence", 0.8),
                            "element": data.get("element", element_description),
                        }
                except Exception as e:
                    if "429" in str(e) or "Rate limit" in str(e):
                        self._cloud_rate_limited = True
                        break
                    continue

        return {"found": False, "x": 0, "y": 0, "confidence": 0.0, "element": "not_found"}

    async def describe_screen(self, image_path: str) -> str:
        """General screen understanding — returns text description of what's visible."""
        return await self.analyze_screenshot(
            image_path,
            "Describe what you see on this screen. List all visible UI elements, "
            "buttons, text fields, labels, and their approximate positions. "
            "Be specific about app names, window titles, and interactive elements."
        )

    async def find_coords(self, image_path: str, prompt: str) -> tuple:
        """Find pixel coordinates (x, y) for a prompt using find_element_coordinates."""
        res = await self.find_element_coordinates(image_path, prompt)
        if res and res.get("found"):
            return (res.get("x", 0), res.get("y", 0))
        return None
