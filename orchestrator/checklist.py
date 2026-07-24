"""
orchestrator/checklist.py
=========================
Two-stage AgentOS interactive UI:
  Stage 1 — Goal Expansion: Show smart sub-goal checklist, let user pick which to execute
  Stage 2 — Task Preview: Show the generated DAG steps and confirm execution
"""

CATEGORY_ICONS = {
    "web":           "🌐",
    "app":           "💻",
    "system":        "⚙️",
    "communication": "💬",
    "reminder":      "⏰",
    "gui_navigation":"🖥️",
    "default":       "▶️",
}


def display_goal_checklist(goals: list, user_prompt: str, interactive: bool = True) -> list:
    """
    Stage 1: Show expanded sub-goals and let user pick which ones to execute.
    Returns the list of selected goal strings.
    """
    import sys
    if not goals:
        return [user_prompt]

    # Non-interactive / non-TTY mode: auto-select all tasks and execute immediately
    if not interactive or not sys.stdin.isatty():
        print(f"\n[AgentOS] Auto-confirming tasks: {[g['task'] for g in goals]}")
        return [g["task"] for g in goals]

    # If only 1 goal (simple task), skip selection and just confirm
    if len(goals) == 1 and not goals[0].get("needs_confirm"):
        print(f"\n[AgentOS] Task: {goals[0]['task']}")
        return [goals[0]["task"]]

    selected = {g["id"]: True for g in goals}
    _print_goals(goals, selected, user_prompt)

    print("\n  Commands: [number] toggle  |  [all] select all  |  [none] clear  |  [Enter] run selected  |  [q] quit")

    while True:
        try:
            user_input = input("\n  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            # Non-interactive fallback: auto-select all
            return [g["task"] for g in goals]

        if user_input in ("", "go", "y", "yes", "run"):
            chosen = [g for g in goals if selected.get(g["id"], False)]
            if not chosen:
                print("  [!] No tasks selected. Select at least one or type 'q' to quit.")
                continue

            # Warn about irreversible actions
            confirm_needed = [g for g in chosen if g.get("needs_confirm")]
            if confirm_needed:
                print("\n  ⚠️  These actions are irreversible and need confirmation:")
                for g in confirm_needed:
                    print(f"     • {g['task']}")
                c = input("\n  Proceed? [y/N]: ").strip().lower()
                if c not in ("y", "yes"):
                    continue

            return [g["task"] for g in chosen]

        elif user_input in ("q", "quit", "cancel", "exit"):
            print("  [AgentOS] Cancelled.")
            return []

        elif user_input == "all":
            for gid in selected:
                selected[gid] = True
            _print_goals(goals, selected, user_prompt)

        elif user_input == "none":
            for gid in selected:
                selected[gid] = False
            _print_goals(goals, selected, user_prompt)

        elif user_input.isdigit():
            gid = int(user_input)
            if gid in selected:
                selected[gid] = not selected[gid]
            _print_goals(goals, selected, user_prompt)

        elif "," in user_input:
            # Multi-select: "1,3,5"
            for part in user_input.split(","):
                part = part.strip()
                if part.isdigit():
                    gid = int(part)
                    if gid in selected:
                        selected[gid] = not selected[gid]
            _print_goals(goals, selected, user_prompt)

        else:
            print("  Commands: [number] toggle  |  [all/none]  |  [Enter] run  |  [q] quit")


def _print_goals(goals: list, selected: dict, title: str):
    """Print the beautiful goal selection checklist."""
    print()
    print("  ╔══════════════════════════════════════════════════════════════╗")
    print(f"  ║  🤖 AgentOS — Smart Task Expansion                          ║")
    print(f"  ║  Goal: {title[:54]:<54}║")
    print("  ╠══════════════════════════════════════════════════════════════╣")

    for g in goals:
        gid = g["id"]
        task = g["task"]
        cat = g.get("category", "default")
        icon = CATEGORY_ICONS.get(cat, CATEGORY_ICONS["default"])
        needs_confirm = g.get("needs_confirm", False)
        check = "✓" if selected.get(gid, True) else "○"
        confirm_tag = " ⚠️ " if needs_confirm else "   "

        # Truncate long tasks
        if len(task) > 52:
            task = task[:49] + "..."

        print(f"  ║  [{check}] {gid}. {icon} {task:<52}{confirm_tag}║")

    sel_count = sum(1 for v in selected.values() if v)
    print("  ╠══════════════════════════════════════════════════════════════╣")
    print(f"  ║  {sel_count}/{len(goals)} tasks selected. Press Enter to execute.               ║")
    print("  ╚══════════════════════════════════════════════════════════════╝")


def display_checklist(task_graph: dict, interactive: bool = True) -> dict | None:
    """
    Stage 2: Show the generated DAG steps and confirm/filter before execution.
    If interactive=False, auto-executes without confirmation.
    """
    steps = task_graph.get("steps", [])
    task_id = task_graph.get("task_id", "anonymous")

    if not steps:
        print("[Checklist] No steps to display.")
        return task_graph

    selected = {s["step_id"]: True for s in steps}
    _print_checklist(steps, selected, task_id)

    if not interactive:
        print("\n[Checklist] Executing plan...")
        return task_graph

    print("\n  Commands: [Enter] execute all  |  [number] toggle step  |  [q] cancel")
    while True:
        try:
            user_input = input("\n  > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return None

        if user_input in ("", "go", "y", "yes"):
            selected_ids = {sid for sid, sel in selected.items() if sel}
            if not selected_ids:
                print("  [!] No steps selected.")
                continue
            issues = _check_dependencies(steps, selected_ids)
            if issues:
                for issue in issues:
                    print(f"  ! {issue}")
                c = input("  Proceed anyway? [y/N]: ").strip().lower()
                if c not in ("y", "yes"):
                    continue
            filtered = [s for s in steps if s["step_id"] in selected_ids]
            return {"task_id": task_id, "steps": filtered}

        elif user_input in ("q", "quit", "cancel"):
            print("  [AgentOS] Cancelled.")
            return None

        elif user_input.isdigit():
            sid = int(user_input)
            if sid in selected:
                selected[sid] = not selected[sid]
            _print_checklist(steps, selected, task_id)

        else:
            print("  Commands: [Enter] execute  |  [number] toggle  |  [q] cancel")


def _print_checklist(steps: list, selected: dict, task_id: str):
    """Print formatted DAG step checklist."""
    print()
    print("  ╔══════════════════════════════════════════════════════════════╗")
    print(f"  ║  📋 Execution Plan: {task_id:<43}║")
    print("  ╠══════════════════════════════════════════════════════════════╣")

    for s in steps:
        sid = s["step_id"]
        check = "✓" if selected.get(sid, True) else "○"
        action = s.get("action", "?")
        target = s.get("target", "?")
        if len(target) > 44:
            target = target[:41] + "..."
        deps = s.get("depends_on", [])
        dep_str = f"→{deps[0]}" if deps else "    "
        print(f"  ║  [{check}] {sid}. {action:<18} {target:<44}║")

    print("  ╚══════════════════════════════════════════════════════════════╝")


def _check_dependencies(steps: list, selected_ids: set) -> list:
    import re
    issues = []
    for s in steps:
        sid = s["step_id"]
        if sid not in selected_ids:
            continue
        for dep in s.get("depends_on", []):
            d_match = re.search(r'\d+', str(dep))
            dep_id = int(d_match.group(0)) if d_match else dep
            if dep_id not in selected_ids:
                issues.append(f"Step {sid} depends on step {dep_id} which is not selected")
    return issues
