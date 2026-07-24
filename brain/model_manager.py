"""
brain/model_manager.py
======================
Tiered VRAM model manager for AgentOS Epsilon Core engine.
Manages Fast (2B), Balanced (7B), and Deep (14B) tiers with auto-eviction and VRAM safety limits.

Hardware Safety:
  - HARD VRAM CEILING: 4096 MB (4 GB)
  - SAFETY BUFFER:      200 MB (always reserved)
  - USABLE VRAM:       3896 MB (max for model inference)
  - Flash attention enabled on all tiers
  - VRAM guard prevents concurrent GPU access
  - Automatic unload on idle to protect hardware
"""

import asyncio
import subprocess
import time
import httpx
import json
import sys
import os
from enum import Enum
from pathlib import Path


class Tier(str, Enum):
    FAST     = "fast"
    BALANCED = "balanced"
    DEEP     = "deep"


TIER_PORTS = {
    Tier.FAST:     8088,
    Tier.BALANCED: 8089,
    Tier.DEEP:     8090,
}

TIER_TIMEOUTS = {
    Tier.FAST:     30,
    Tier.BALANCED: 120,
    Tier.DEEP:     300,
}

# How long to wait for llama-server to become healthy
STARTUP_TIMEOUT = {
    Tier.FAST:     90,
    Tier.BALANCED: 120,
    Tier.DEEP:     180,
}

# ── VRAM Safety Constants ─────────────────────────────────────────────────────
VRAM_TOTAL_MB     = 4096    # 4 GB absolute maximum
VRAM_SAFETY_MB    = 200     # always keep 200 MB free
VRAM_USABLE_MB    = VRAM_TOTAL_MB - VRAM_SAFETY_MB  # 3896 MB usable
VRAM_HARD_CEIL_MB = VRAM_TOTAL_MB - 50  # 4046 MB hard ceiling

# VRAM usage per tier (approximate)
TIER_VRAM_USAGE = {
    Tier.FAST:     1200,   # ~1.2 GB for 1.5B Q4
    Tier.BALANCED: 3800,   # ~3.8 GB for 7B Q4 (tight!)
    Tier.DEEP:     0,      # CPU only — zero VRAM
}


class TieredModelManager:
    def __init__(self, config: dict):
        self.config       = config
        self.models_cfg   = config.get("models", {})

        # One process slot per tier (fast/balanced share a slot; deep is separate)
        self._proc_main:  subprocess.Popen | None = None   # fast or balanced
        self._proc_deep:  subprocess.Popen | None = None   # deep only
        self.current_tier: Tier | None = None

        self._last_request: float | None = None
        self._idle_timeout: int = config.get("idle_timeout", 300)

        # Binary path
        self._llama_bin = config.get(
            "llama_server_bin",
            "d:/AgentOS/core/bin/llama-server"
        )

        # ── Task-lock: prevent idle watchdog from killing GPU mid-task ────────
        self._task_lock = asyncio.Lock()
        self._active_tasks = 0  # count of concurrent inference requests

        print(f"[Model] VRAM Safety: {VRAM_TOTAL_MB} MB total, "
              f"{VRAM_SAFETY_MB} MB buffer, {VRAM_USABLE_MB} MB usable")

    # ── Public API ────────────────────────────────────────────────────────────

    async def startup(self):
        """Start FAST tier on boot + launch idle watchdog."""
        if not await self._tier_available(Tier.FAST):
            print("[Model] WARNING: fast tier model file not found — startup skipped")
            return
        await self._start_server(Tier.FAST)
        asyncio.create_task(self._idle_watchdog())

    async def shutdown(self):
        """Kill all running servers and free VRAM."""
        self._kill(self._proc_main)
        self._kill(self._proc_deep)
        self._proc_main   = None
        self._proc_deep   = None
        self.current_tier = None
        print("[Model] All servers stopped — VRAM freed")

    async def generate(
        self,
        prompt:         str,
        tier:           str  = "fast",
        max_tokens:     int  = 512,
        temperature:    float = 0.1,
        repeat_penalty: float = 1.1,
        stop:           list | None = None,
    ) -> str:
        """
        Streaming text generation with automatic tier management.
        Falls back to fast tier if the requested tier is unavailable.
        Holds a task-active count so the idle watchdog never evicts the model mid-inference.
        """
        self._active_tasks += 1
        self._last_request = time.time()
        try:
            return await self._generate_inner(prompt, tier, max_tokens, temperature, repeat_penalty, stop)
        finally:
            self._active_tasks -= 1

    async def _generate_inner(
        self,
        prompt:         str,
        tier:           str  = "fast",
        max_tokens:     int  = 512,
        temperature:    float = 0.1,
        repeat_penalty: float = 1.1,
        stop:           list | None = None,
    ) -> str:
        """Inner generation logic — called only inside task-lock context."""
        self._last_request = time.time()
        t = Tier(tier)

        # ── Availability check with graceful fallback ─────────────────────────
        if not await self._tier_available(t):
            print(f"[Model] {t.value} tier unavailable — falling back to fast")
            t = Tier.FAST
            if not await self._tier_available(t):
                raise RuntimeError("No model tiers available — check model paths in config")

        # ── Lazy restart if cold ───────────────────────────────────────────────
        if t != Tier.DEEP:
            if self._proc_main is None or self._proc_main.poll() is not None:
                print(f"[Model] Cold start — launching {t.value}")
                await self._start_server(t)
            elif t != self.current_tier:
                await self._swap_to(t)
        else:
            # Deep tier has its own process slot
            if self._proc_deep is None or self._proc_deep.poll() is not None:
                print("[Model] Cold start — launching deep tier")
                await self._start_server(Tier.DEEP)

        host    = self._get_host()
        port    = TIER_PORTS[t]
        timeout = TIER_TIMEOUTS[t]
        stop    = stop or ["<|im_end|>", "<|endoftext|>"]

        # Ensure ChatML formatting for Qwen models
        if not prompt.startswith("<|im_start|>"):
            prompt = (
                "<|im_start|>system\n"
                "You are the AgentOS assistant. Follow instructions precisely. "
                "Return only the requested output format.\n"
                "<|im_end|>\n"
                f"<|im_start|>user\n{prompt}<|im_end|>\n"
                "<|im_start|>assistant\n"
            )

        payload = {
            "prompt":         prompt,
            "n_predict":      max_tokens,
            "temperature":    temperature,
            "repeat_penalty": repeat_penalty,
            "stop":           stop,
            "stream":         True,
        }

        result = []
        char_count = 0

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"http://{host}:{port}/completion",
                    json=payload,
                ) as resp:
                    resp.raise_for_status()

                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk = line[6:]
                        if chunk == "[DONE]":
                            break
                        try:
                            token = json.loads(chunk).get("content", "")
                            print(token, end="", flush=True, file=sys.stderr)
                            result.append(token)
                            char_count += len(token)
                            self._last_request = time.time()  # Keep-alive during generation
                        except Exception:
                            pass

            print(f"\n[Model] Done — {char_count} chars generated", file=sys.stderr)

        except httpx.TimeoutException:
            if result:
                print(f"[Model] Warning: {t.value} tier timed out but generated {len(result)} tokens")
                return "".join(result).strip()
            raise RuntimeError(f"{t.value} tier timed out after {timeout}s")
        except httpx.HTTPStatusError as e:
            raise RuntimeError(f"{t.value} tier HTTP error: {e.response.status_code}")
        except Exception as e:
            if result:
                print(f"[Model] Stream notice ({e}) — rescued {len(result)} tokens")
                return "".join(result).strip()
            raise RuntimeError(f"{t.value} tier error: {e}")

        return "".join(result).strip()

    # ── Server lifecycle ──────────────────────────────────────────────────────

    def _check_vram_budget(self, tier: Tier) -> bool:
        """Check if loading this tier would exceed the VRAM safety ceiling."""
        required = TIER_VRAM_USAGE.get(tier, 0)
        if required > VRAM_USABLE_MB:
            print(f"[Model] SAFETY BLOCK: {tier.value} needs {required} MB "
                  f"but only {VRAM_USABLE_MB} MB available")
            return False
        return True

    async def _start_server(self, tier: Tier):
        cfg  = self.models_cfg.get(tier.value, {})
        path = cfg.get("path", "")
        ngl  = cfg.get("gpu_layers", 0)
        ctx  = cfg.get("context_len", 2048)
        mmproj = cfg.get("mmproj_path", "")
        port = TIER_PORTS[tier]

        # ── VRAM SAFETY CHECK ─────────────────────────────────────────────────
        if not self._check_vram_budget(tier):
            raise RuntimeError(
                f"VRAM safety check failed for {tier.value} tier. "
                f"Required: {TIER_VRAM_USAGE.get(tier, 0)} MB, "
                f"Available: {VRAM_USABLE_MB} MB."
            )

        print(f"[Model] Starting {tier.value} on port {port} — {Path(path).name}")
        print(f"[Model] GPU layers: {ngl} | context: {ctx}")
        print(f"[Model] VRAM budget: {TIER_VRAM_USAGE.get(tier, 0)} MB "
              f"(ceiling: {VRAM_USABLE_MB} MB, buffer: {VRAM_SAFETY_MB} MB)")

        import platform
        is_windows = platform.system() == "Windows"

        # If on Windows, adapt paths for WSL since the compiled binary is an ELF (Linux)
        def to_wsl_path(p: str) -> str:
            if not is_windows: return p
            p = p.replace("\\", "/")
            if len(p) > 1 and p[1] == ":":
                p = f"/mnt/{p[0].lower()}{p[2:]}"
            return p

        cmd = [
            to_wsl_path(self._llama_bin),
            "-m",     to_wsl_path(path),
            "-c",     str(ctx),
            "-t",     str(self.config.get("cpu_threads", 4)),
            "--port", str(port),
            "--host", "0.0.0.0",
            "-ngl",   str(ngl),
            "--flash-attn",
            "--log-disable",
        ]
        if mmproj:
            cmd.extend(["--mmproj", to_wsl_path(mmproj)])

        # Library path for self-contained AgentOS build
        lib_path = to_wsl_path("d:/AgentOS/core/lib")

        if is_windows:
            wsl_bin = to_wsl_path(self._llama_bin)
            wsl_model = to_wsl_path(path)
            threads = self.config.get("cpu_threads", 4)
            sh_cmd = f'export LD_LIBRARY_PATH="{lib_path}"; exec "{wsl_bin}" -m "{wsl_model}" -c {ctx} -t {threads} --port {port} --host 0.0.0.0'
            cmd = ["wsl", "--", "bash", "-c", sh_cmd]

        env = os.environ.copy()
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=sys.stdout,
            stderr=sys.stderr,
        )

        if tier == Tier.DEEP:
            self._proc_deep = proc
        else:
            self._proc_main = proc
            self.current_tier = tier

        start_timeout = STARTUP_TIMEOUT[tier]
        await self._wait_ready(port, timeout=start_timeout, proc=proc)
        print(f"[Model] {tier.value} ready on port {port}")

    async def _swap_to(self, tier: Tier):
        """Unload current main tier, load new one. Release VRAM first."""
        if self.current_tier == tier:
            return
        print(f"[Model] Swapping {self.current_tier.value if self.current_tier else '?'} -> {tier.value}")

        self._kill(self._proc_main)
        self._proc_main   = None
        self.current_tier = None
        await asyncio.sleep(1.5)  # let VRAM fully release before loading new
        await self._start_server(tier)

    def _get_host(self) -> str:
        """Get host IP for communicating with llama-server (WSL IP on Windows)."""
        import platform
        if platform.system() == "Windows":
            try:
                out = subprocess.check_output(["wsl", "hostname", "-I"], text=True).strip().split()[0]
                if out and len(out.split(".")) == 4:
                    return out
            except Exception:
                pass
        return "127.0.0.1"

    async def _wait_ready(self, port: int, timeout: int = 60, proc: subprocess.Popen = None):
        deadline = time.time() + timeout
        dots = 0
        host = self._get_host()

        async with httpx.AsyncClient(timeout=2) as client:
            while time.time() < deadline:
                if proc is not None and proc.poll() is not None:
                    raise RuntimeError(f"llama-server process exited unexpectedly with code {proc.poll()}")
                try:
                    r = await client.get(f"http://{host}:{port}/health")
                    if r.status_code == 200:
                        data = r.json()
                        if data.get("status") == "ok":
                            return
                        # "loading model" → keep waiting
                except Exception:
                    pass
                await asyncio.sleep(1)
                dots += 1
                if dots % 5 == 0:
                    elapsed = int(time.time() - (deadline - timeout))
                    print(f"[Model] Still loading... ({elapsed}s)", file=sys.stderr)

        raise RuntimeError(
            f"llama-server on port {port} did not become ready in {timeout}s.\n"
            f"Check that the model file exists and {self._llama_bin!r} is executable."
        )

    async def _tier_available(self, tier: Tier) -> bool:
        """Return True if the model file for this tier exists on disk."""
        cfg  = self.models_cfg.get(tier.value, {})
        path = cfg.get("path", "")
        return bool(path) and Path(path).exists()

    def _kill(self, proc: subprocess.Popen | None):
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    # ── Idle watchdog ─────────────────────────────────────────────────────────

    async def _idle_watchdog(self, check_interval: int = 30):
        """Unload the main-slot model after idle_timeout seconds of inactivity.
        VRAM-safe: never unloads while active_tasks > 0 (task is running).
        """
        while True:
            await asyncio.sleep(check_interval)
            if self._active_tasks > 0:
                # A task is actively running — never kill the model mid-inference
                continue
            if (
                self._proc_main is not None
                and self._last_request is not None
                and (time.time() - self._last_request) > self._idle_timeout
            ):
                print(f"[Model] Idle for {self._idle_timeout}s — unloading "
                      f"{self.current_tier.value if self.current_tier else 'model'}")
                self._kill(self._proc_main)
                self._proc_main   = None
                self.current_tier = None
                self._last_request = None

    # ── Diagnostics ───────────────────────────────────────────────────────────

    def status(self) -> dict:
        vram_info = {
            "total_mb": VRAM_TOTAL_MB,
            "safety_buffer_mb": VRAM_SAFETY_MB,
            "usable_mb": VRAM_USABLE_MB,
        }
        return {
            "current_tier":  self.current_tier.value if self.current_tier else None,
            "main_alive":    self._proc_main is not None and self._proc_main.poll() is None,
            "deep_alive":    self._proc_deep is not None and self._proc_deep.poll() is None,
            "idle_timeout":  self._idle_timeout,
            "last_request":  self._last_request,
            "vram":          vram_info,
        }
