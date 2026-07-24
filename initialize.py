"""Initialize a local AgentOS development/runtime environment.

This script is intentionally safe to rerun. It installs Python dependencies,
checks for Ollama, optionally installs Ollama through winget, pulls the local
vision model from config.yaml, and creates runtime directories.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"


def run(command: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    print(f"[AgentOS Setup] Running: {' '.join(command)}")
    return subprocess.run(command, cwd=ROOT, check=check)


def configured_value(name: str, default: str) -> str:
    """Read simple scalar values without requiring PyYAML to be installed."""
    if not CONFIG_PATH.exists():
        return default
    prefix = f"  {name}:"
    for line in CONFIG_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            value = line.split(":", 1)[1].strip().strip('"\'')
            return value or default
    return default


def install_python_dependencies() -> None:
    requirements = ROOT / "requirements.txt"
    if requirements.exists():
        run([sys.executable, "-m", "pip", "install", "-r", str(requirements)])


def ensure_ollama(install_if_missing: bool) -> None:
    ollama = shutil.which("ollama")
    if not ollama and install_if_missing:
        winget = shutil.which("winget")
        if not winget:
            raise RuntimeError(
                "Ollama is not installed and winget is unavailable. "
                "Install Ollama from https://ollama.com/download/windows."
            )
        run([winget, "install", "--id", "Ollama.Ollama", "--exact", "--accept-source-agreements", "--accept-package-agreements"])
        ollama = shutil.which("ollama")

    if not ollama:
        print("[AgentOS Setup] Ollama not found; skipping local vision model pull.")
        print("[AgentOS Setup] Install Ollama, then rerun this script.")
        return

    model = configured_value("model", "llava:latest")
    run([ollama, "pull", model])


def create_runtime_directories() -> None:
    for relative_path in ("tmp/vision", "tmp", "credentials", "secrets"):
        (ROOT / relative_path).mkdir(parents=True, exist_ok=True)


def check_epsilon_assets() -> None:
    expected = [
        ROOT / "core" / "bin" / "llama-server",
        ROOT / "core" / "models" / "fast" / "model.gguf",
        ROOT / "core" / "models" / "balanced" / "model.gguf",
        ROOT / "core" / "models" / "deep" / "model.gguf",
    ]
    missing = [path for path in expected if not path.exists()]
    if missing:
        print("[AgentOS Setup] Missing Epsilon runtime assets:")
        for path in missing:
            print(f"  - {path.relative_to(ROOT)}")
        print(
            "[AgentOS Setup] These large, machine-specific files are excluded "
            "from Git. Copy them into the paths above before starting Epsilon."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up AgentOS locally.")
    parser.add_argument(
        "--install-ollama",
        action="store_true",
        help="Install Ollama with winget when it is missing.",
    )
    parser.add_argument(
        "--skip-python",
        action="store_true",
        help="Skip installing requirements.txt dependencies.",
    )
    args = parser.parse_args()

    if os.name != "nt":
        print("[AgentOS Setup] Warning: this project currently targets Windows.")

    create_runtime_directories()
    check_epsilon_assets()
    if not args.skip_python:
        install_python_dependencies()
    ensure_ollama(args.install_ollama)

    print("[AgentOS Setup] Initialization complete.")
    print("[AgentOS Setup] Start Epsilon with: python -m brain.epsilon_server")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
