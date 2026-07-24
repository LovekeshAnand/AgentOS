"""
executors/windows/windows_bridge.py
===================================
Executes local Windows shell operations (PowerShell/Win32) and logs events
to the memory pattern logging engine.
"""

import subprocess
import os
import datetime
from memory.retrieval import log_app_launch

class WindowsExecutor:
    def run_powershell(self, command: str) -> str:
        """Run a PowerShell command and return output."""
        print(f"[WindowsExecutor] Executing PowerShell: {command}")
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return res.stdout.strip()
        except subprocess.CalledProcessError as e:
            print(f"[WindowsExecutor] PowerShell failed. Error: {e.stderr}")
            return f"Error: {e.stderr}"

    def open_application(self, app_name: str, launch_path: str = None):
        """Launches a Windows program and logs the action context to memory."""
        print(f"[WindowsExecutor] Launching application: {app_name}")
        
        # Simple logging of trigger context (e.g., morning, afternoon, etc.)
        hour = datetime.datetime.now().hour
        time_context = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
        
        log_app_launch(app_name, time_context)
        
        if launch_path:
            try:
                subprocess.Popen([launch_path])
            except Exception as e:
                print(f"[WindowsExecutor] Could not launch via path: {e}")
        else:
            # Fallback to start-process command
            self.run_powershell(f"Start-Process {app_name}")
