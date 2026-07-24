"""
brain/router.py
================
The ModelRouter manages model tier selection.
Adapted from Epsilon Core engine, tailored for OS automation intents.

Core responsibilities:
  1. Score request complexity (1-10) to pick the right tier
  2. Load the correct model tier (fast, balanced, deep)
  3. Support explicit user overrides ("use fast:", "use deep:")

Complexity scoring logic for AgentOS:
  - Simple messaging, app launches, single actions → score 1-3 → fast (1.5B)
  - Multi-step GUI navigation, form filling, settings configuration → score 4-7 → balanced (7B)
  - Multi-platform workflows, deep research, complex DAG planning → score 8-10 → deep (33B / CPU)
"""

import time
from pathlib import Path
from brain.model import ModelServer


COMPLEXITY_SIGNALS = {
    # High complexity — multi-system / workflow planning (+3 each)
    "workflow":             3,
    "multi-step":           3,
    "full setup":           3,
    "automate all":         3,
    "organize files":       3,
    "cross-platform":       3,
    "entire project":       3,
    "sync data":            3,

    # Medium complexity — GUI navigation & multi-app actions (+2 each)
    "navigate to":          2,
    "search and send":      2,
    "fill form":            2,
    "configure":            2,
    "book":                 2,
    "find and click":       2,
    "extract data":         2,
    "compare":              2,

    # Low complexity — single commands & messages (+1 each)
    "open app":             1,
    "text":                 1,
    "send message":         1,
    "launch":               1,
    "click":                1,
    "type":                 1,
}

TIER_OVERRIDES = {
    "use fast:":      "fast",
    "use balanced:":  "balanced",
    "use deep:":      "deep",
    "quick:":         "fast",
    "deep:":          "deep",
}


class ModelRouter:
    """Manages model tier routing based on intent complexity scoring."""

    def __init__(self, config: dict):
        self.config          = config
        self.models_config   = config.get("models", {})
        self.routing_config  = config.get("routing", {
            "fast_max": 3, "balanced_max": 7, "deep_min": 8
        })

        self._active_server: ModelServer = None
        self._active_tier:   str         = None
        self._last_used:     float       = time.time()
        self._available_tiers = self._detect_available_tiers()

        print(f"[ModelRouter] Available tiers: {self._available_tiers}")

    def _detect_available_tiers(self) -> list:
        available = []
        for tier_name, tier_config in self.models_config.items():
            path = tier_config.get("path", "")
            if Path(path).exists():
                available.append(tier_name)
                print(f"[ModelRouter] Found {tier_name} model: {path}")
            else:
                print(f"[ModelRouter] {tier_name} model not found at {path} — tier unavailable")
        return available

    def score_complexity(self, prompt: str) -> int:
        """Score request complexity from 1-10."""
        lower = prompt.lower()
        score = 1

        for keyword, points in COMPLEXITY_SIGNALS.items():
            if keyword in lower:
                score += points

        word_count = len(prompt.split())
        if word_count > 20:
            score += 1
        if word_count > 50:
            score += 2

        if prompt.count("\n") > 5:
            score += 1

        return min(score, 10)

    def pick_tier(self, prompt: str) -> str:
        """Decide which tier should handle this request."""
        lower = prompt.lower()

        # Check explicit overrides
        for prefix, tier in TIER_OVERRIDES.items():
            if lower.startswith(prefix):
                if tier in self._available_tiers:
                    print(f"[ModelRouter] Explicit override: using {tier} tier")
                    return tier

        # Auto routing
        score = self.score_complexity(prompt)
        print(f"[ModelRouter] Complexity score: {score}/10")

        fast_max     = self.routing_config.get("fast_max", 3)
        balanced_max = self.routing_config.get("balanced_max", 7)

        if score <= fast_max:
            ideal = "fast"
        elif score <= balanced_max:
            ideal = "balanced"
        else:
            ideal = "deep"

        if ideal in self._available_tiers:
            return ideal

        # Fallback cascade
        for fallback in ["fast", "balanced", "deep"]:
            if fallback in self._available_tiers:
                print(f"[ModelRouter] {ideal} unavailable — falling back to {fallback}")
                return fallback

        raise RuntimeError("No model tiers available. Check model paths in config.yaml")

    def shutdown(self) -> None:
        if self._active_server:
            self._active_server.shutdown()
            self._active_server = None
            self._active_tier   = None
