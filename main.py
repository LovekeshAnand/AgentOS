"""
main.py
=======
AgentOS CLI orchestrator.

Two-phase intelligent pipeline:
  Phase 1 — Goal Expansion: LLM breaks the user's request into specific sub-tasks
  Phase 2 — Selection: User picks which sub-tasks to run (with smart defaults)
  Phase 3 — Plan + Execute: Each selected sub-task gets its own DAG plan and executes
"""

import sys
import os
import yaml
import asyncio
import json
import datetime

# Force UTF-8 output on Windows (prevents cp1252 UnicodeEncodeError)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# Enable DPI Awareness safely so screen capture and click coordinates match 1:1
try:
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

from memory.db import init_db
from memory.retrieval import add_episode, get_proactive_patterns, set_preference, get_preferences
from brain.epsilon_client import EpsilonClient
from brain.vision import VisionClient
from brain.prompts import INTENT_SYSTEM_PROMPT, INTENT_USER_TEMPLATE, REFLECTION_SYSTEM_PROMPT
from orchestrator.planner import Planner
from orchestrator.checklist import display_goal_checklist, display_checklist
from orchestrator.task_graph import TaskGraphExecutor
from executors.android.android_navigator import AndroidNavigator
from executors.windows.windows_navigator import WindowsNavigator

CONFIG_PATH = "d:/AgentOS/config.yaml"


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError("config.yaml not found. Please check setup.")
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)


def _print_banner():
    print()
    print("  ╔══════════════════════════════════════════════════════════════╗")
    print("  ║          🤖  AgentOS  —  Intelligent OS Layer  v3.0         ║")
    print("  ║          Vision  •  Planning  •  Execution  •  Memory       ║")
    print("  ╚══════════════════════════════════════════════════════════════╝")
    print()


async def main_async():
    _print_banner()

    # 1. Initialize Memory DB
    init_db()
    prefs = get_preferences()
    if not prefs:
        set_preference("user_name", "Alex")
        set_preference("preferred_tone", "casual and direct")
        set_preference("contact_mom", "Mom")

    # 2. Load Configuration & Initialize Subsystems
    config = load_config()
    epsilon = EpsilonClient(f"http://localhost:{config.get('server_port', 8085)}")
    vision = VisionClient(config)
    android_nav = AndroidNavigator(vision, config.get("adb_path", "d:/platform-tools/adb.exe"))
    windows_nav = WindowsNavigator(vision)
    planner = Planner(epsilon_client=epsilon, config=config)
    executor = TaskGraphExecutor(config, android_nav=android_nav, windows_nav=windows_nav)

    # 3. Capture User Input
    if len(sys.argv) > 1:
        user_prompt = " ".join(sys.argv[1:])
    else:
        print("  What do you want to do? (e.g. 'I want to go to Goa tomorrow' or 'play a song')")
        print()
        try:
            user_prompt = input("  ▶ ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[AgentOS] Goodbye.")
            return

    if not user_prompt:
        print("[AgentOS] Empty prompt. Exiting.")
        return

    # 4. Proactive Pattern Check
    hour = datetime.datetime.now().hour
    time_context = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    suggestions = get_proactive_patterns(time_context)
    if suggestions:
        print(f"\n  💡 Based on your {time_context} habits:")
        for sug in suggestions[:2]:
            print(f"     → {' + '.join(sug.get('sequence', []))}")

    # ─────────────────────────────────────────────────────────────────
    # PHASE 1 — Goal Expansion (what does the user actually need?)
    # ─────────────────────────────────────────────────────────────────
    goals = await planner.expand_goal(user_prompt)

    # Show goal selection UI
    selected_tasks = display_goal_checklist(goals, user_prompt)
    if not selected_tasks:
        print("[AgentOS] No tasks selected. Exiting.")
        return

    # ─────────────────────────────────────────────────────────────────
    # PHASE 2 — Plan + Execute each selected sub-task
    # ─────────────────────────────────────────────────────────────────
    total = len(selected_tasks)
    completed = 0

    for idx, task_str in enumerate(selected_tasks, 1):
        print(f"\n  {'─'*62}")
        print(f"  🔄 Task {idx}/{total}: {task_str}")
        print(f"  {'─'*62}")

        # Plan this specific sub-task
        try:
            task_graph = await planner.plan(task_str)
        except Exception as e:
            print(f"  [!] Planning failed for '{task_str}': {e}")
            continue

        # Show DAG plan, get confirmation (auto-confirm if single step)
        if len(task_graph.get("steps", [])) == 1:
            # Single-step tasks: auto-execute without confirmation prompt
            filtered_graph = task_graph
            print(f"  ✓ Plan: {task_graph['steps'][0]['action']} → {task_graph['steps'][0]['target'][:60]}")
        else:
            filtered_graph = display_checklist(task_graph, interactive=(total == 1))

        if not filtered_graph:
            print(f"  [AgentOS] Skipped: {task_str}")
            continue

        # Execute
        try:
            success = await executor.execute_graph(filtered_graph)
            outcome = "success" if success else "failed"
            status_icon = "✅" if success else "❌"
            print(f"\n  {status_icon} Task {idx}: {'Completed' if success else 'Failed'} — {task_str[:60]}")
            if success:
                completed += 1
        except Exception as e:
            print(f"  [!] Execution error for '{task_str}': {e}")
            outcome = "error"

        # Log episode to memory (non-blocking, fast — no embeddings loading per task)
        try:
            add_episode(raw_text=task_str, category="task", outcome=outcome)
        except Exception:
            pass

    # ─────────────────────────────────────────────────────────────────
    # PHASE 3 — Post-session Reflection (optional, non-blocking)
    # ─────────────────────────────────────────────────────────────────
    print(f"\n  {'═'*62}")
    print(f"  🤖 AgentOS Session Complete: {completed}/{total} tasks succeeded.")
    print(f"  {'═'*62}\n")

    if completed > 0 and total > 0:
        log_summary = f"User: '{user_prompt}'. Completed {completed}/{total} tasks."
        reflect_prompt = REFLECTION_SYSTEM_PROMPT + "\n\nExecution Log:\n" + log_summary
        try:
            reflect_response = await epsilon.generate(
                reflect_prompt, tier="fast", max_tokens=200, temperature=0.1
            )
            j = reflect_response.strip()
            s, e_ = j.find("{"), j.rfind("}") + 1
            if s >= 0 and e_ > s:
                rd = json.loads(j[s:e_])
                print(f"  📝 {rd.get('summary', 'Done')}\n")
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main_async())
