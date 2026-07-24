"""
brain/epsilon_client.py
=======================
Client helper to communicate with the Epsilon Brain FastAPI server.
Supports text generation (planning, intent, reflection) and vision requests.
Text generation is local, and vision is local-first. Cloud vision is controlled
by the server configuration.
"""

import httpx
import json


class EpsilonClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8085"):
        self.base_url = base_url

    # Fast model has 2048 context. At ~4 chars/token, keep ~1500 chars max
    # to leave room for the response (max_tokens). This prevents 500 errors.
    MAX_PROMPT_CHARS = 5500  # ~1375 tokens — safe limit for 2048 ctx

    async def generate(self, prompt: str, tier: str = "fast", max_tokens: int = 512,
                       temperature: float = 0.1, stop: list = None) -> str:
        """Raw generation — prompt must be fully formatted (ChatML etc)."""
        # Truncate prompt if too long to avoid context overflow 500 errors
        if len(prompt) > self.MAX_PROMPT_CHARS:
            # Keep the start (system prompt) and tail (user turn + assistant tag)
            head = prompt[:2000]
            tail = prompt[-(self.MAX_PROMPT_CHARS - 2000):]
            prompt = head + "\n...[truncated for context]...\n" + tail

        url = f"{self.base_url}/generate"
        payload = {
            "prompt": prompt,
            "tier": tier,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stop": stop
        }
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Epsilon Server Error: {resp.status_code} - {resp.text}")
            return resp.json().get("result", "")

    async def text_complete(self, system_prompt: str, user_message: str,
                            tier: str = "fast", max_tokens: int = 1024,
                            temperature: float = 0.15) -> str:
        """
        High-level ChatML-formatted completion.
        Handles ChatML wrapping automatically so callers pass clean strings.
        Used for planning, intent classification, reflection.
        """
        chatml_prompt = (
            f"<|im_start|>system\n{system_prompt}<|im_end|>\n"
            f"<|im_start|>user\n{user_message}<|im_end|>\n"
            f"<|im_start|>assistant\n"
        )
        return await self.generate(
            prompt=chatml_prompt,
            tier=tier,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=["<|im_end|>", "<|endoftext|>"]
        )

    async def plan(self, user_request: str, system_prompt: str,
                   context: str = "") -> str:
        """
        Ask the local Epsilon model to generate a task DAG plan.
        Uses the fast tier with a longer token budget for full JSON output.
        Returns raw string (caller parses JSON).
        """
        user_message = f"User Request: {user_request}\nPast Context / Preferences: {context or 'none'}"
        return await self.text_complete(
            system_prompt=system_prompt,
            user_message=user_message,
            tier="fast",
            max_tokens=1024,
            temperature=0.1
        )

    async def is_alive(self) -> bool:
        """Quick health check — returns True if Epsilon server is reachable."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self.base_url}/status")
                return resp.status_code == 200
        except Exception:
            return False

    async def vision_analyze(self, image_path: str, instruction: str) -> str:
        """Send a screenshot to Epsilon server for analysis."""
        url = f"{self.base_url}/vision/analyze"
        payload = {
            "image_path": image_path,
            "instruction": instruction
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Epsilon Vision Error: {resp.text}")
            return resp.json().get("result", "")

    async def find_coords(self, image_path: str, element_description: str) -> dict:
        """Ask Epsilon vision to locate a UI element and return pixel coordinates."""
        url = f"{self.base_url}/vision/coords"
        payload = {
            "image_path": image_path,
            "element_description": element_description
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Epsilon Coords Error: {resp.text}")
            return resp.json().get("result", {})
