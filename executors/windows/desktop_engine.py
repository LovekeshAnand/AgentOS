"""
executors/windows/desktop_engine.py
====================================
Native Windows desktop automation engine for AgentOS.
Provides fast, reliable Win32 + PyAutoGUI + pygetwindow control
for app launch, window focus, input, screenshots, and shell ops.
"""

import os
import re
import time
import ctypes
import subprocess
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Optional

SCREENSHOT_DIR = "d:/AgentOS/tmp"

APP_ALIASES = {
    "antigravity": r"C:\Users\ZBook\AppData\Local\Programs\Antigravity IDE\Antigravity IDE.exe",
    "antigravity ide": r"C:\Users\ZBook\AppData\Local\Programs\Antigravity IDE\Antigravity IDE.exe",
    "antigravity-ide": r"C:\Users\ZBook\AppData\Local\Programs\Antigravity IDE\Antigravity IDE.exe",
    "notepad": "notepad.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "firefox": "firefox.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "code": "code.cmd",
    "vscode": "code.cmd",
    "cursor": "cursor.exe",
}


class DesktopEngine:
    """Low-level Windows desktop control — sync API, no MCP dependency."""

    def __init__(self):
        self._pyautogui = None
        self._gw = None
        self._imagegrab = None
        self._init_deps()

    def _init_deps(self):
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

        try:
            import pyautogui
            pyautogui.FAILSAFE = False
            pyautogui.PAUSE = 0.05
            self._pyautogui = pyautogui
        except ImportError:
            pass

        try:
            import pygetwindow as gw
            self._gw = gw
        except ImportError:
            pass

        try:
            from PIL import ImageGrab
            self._imagegrab = ImageGrab
        except ImportError:
            pass

    @property
    def ready(self) -> bool:
        return self._pyautogui is not None

    # ── Window management ─────────────────────────────────────────────────────

    def list_windows(self) -> list[dict]:
        if not self._gw:
            return []
        result = []
        for w in self._gw.getAllWindows():
            if w.title and w.title.strip():
                result.append({
                    "title": w.title,
                    "left": w.left,
                    "top": w.top,
                    "width": w.width,
                    "height": w.height,
                })
        return result

    def get_active_window_title(self) -> str:
        if self._gw:
            try:
                w = self._gw.getActiveWindow()
                if w and w.title:
                    return w.title
            except Exception:
                pass
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value or "Unknown"
        except Exception:
            return "Unknown"

    def focus_window(self, title_substring: str, workspace: str = None) -> bool:
        """Bring a window to foreground by title or workspace name match."""
        needle = (title_substring or "").lower().strip()
        ws = (workspace or "").lower().strip()

        # pygetwindow path (fast, reliable for most apps)
        if self._gw:
            try:
                candidates = self._gw.getWindowsWithTitle(title_substring)
                if not candidates and needle:
                    candidates = [
                        w for w in self._gw.getAllWindows()
                        if w.title and needle in w.title.lower()
                    ]
                if ws and not candidates:
                    candidates = [
                        w for w in self._gw.getAllWindows()
                        if w.title and ws in w.title.lower()
                    ]
                if candidates:
                    win = candidates[0]
                    if win.isMinimized:
                        win.restore()
                    win.activate()
                    time.sleep(0.3)
                    print(f"[Desktop] Focused: '{win.title}'")
                    return True
            except Exception as e:
                print(f"[Desktop] pygetwindow focus notice: {e}")

        # Win32 fallback with TOPMOST trick
        return self._focus_window_win32(needle, ws)

    def _focus_window_win32(self, needle: str, workspace: str) -> bool:
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            target_hwnd = None
            ws_clean = workspace.replace(" ", "").replace("-", "").replace("_", "") if workspace else ""
            title_clean = needle.replace(" ", "").replace("-", "").replace("_", "")

            def enum_cb(hwnd, _):
                nonlocal target_hwnd
                if user32.IsWindowVisible(hwnd):
                    rect = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    if (rect.right - rect.left) < 300 or (rect.bottom - rect.top) < 200:
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    wtitle = ""
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        wtitle = buf.value.lower()
                    wtitle_clean = wtitle.replace(" ", "").replace("-", "").replace("_", "")
                    if ws_clean and ws_clean in wtitle_clean:
                        target_hwnd = hwnd
                        return False
                    if title_clean and title_clean in wtitle_clean:
                        target_hwnd = hwnd
                        return False
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
            user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

            if not target_hwnd:
                return False

            try:
                user32.AllowSetForegroundWindow(-1)
            except Exception:
                pass

            fg = user32.GetForegroundWindow()
            fg_thread = user32.GetWindowThreadProcessId(fg, None)
            cur_thread = kernel32.GetCurrentThreadId()
            if fg_thread and fg_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fg_thread, True)

            user32.ShowWindow(target_hwnd, 9)
            user32.SetForegroundWindow(target_hwnd)
            user32.BringWindowToTop(target_hwnd)

            if fg_thread and fg_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fg_thread, False)

            print(f"[Desktop] Win32 focused HWND {target_hwnd}")
            return True
        except Exception as e:
            print(f"[Desktop] Win32 focus notice: {e}")
            return False

    # ── Screenshot ────────────────────────────────────────────────────────────

    def screenshot(self, path: str = None) -> Path:
        path = path or os.path.join(SCREENSHOT_DIR, "windows_screen.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)

        # Win32 BitBlt — works from background sessions
        try:
            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32
            w = user32.GetSystemMetrics(0)
            h = user32.GetSystemMetrics(1)
            hdc = user32.GetDC(0)
            mem_dc = gdi32.CreateCompatibleDC(hdc)
            bitmap = gdi32.CreateCompatibleBitmap(hdc, w, h)
            old = gdi32.SelectObject(mem_dc, bitmap)
            gdi32.BitBlt(mem_dc, 0, 0, w, h, hdc, 0, 0, 0x00CC0020)

            import struct
            bmi = ctypes.create_string_buffer(40)
            struct.pack_into("<IiiHHIIiiII", bmi, 0, 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            gdi32.GetDIBits(mem_dc, bitmap, 0, h, buf, bmi, 0)
            gdi32.SelectObject(mem_dc, old)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(0, hdc)

            from PIL import Image
            img = Image.frombytes("RGBA", (w, h), buf, "raw", "BGRA").convert("RGB")
            img.save(path, "PNG")
            return Path(path)
        except Exception as e:
            print(f"[Desktop] BitBlt notice: {e}")

        if self._pyautogui:
            self._pyautogui.screenshot(path)
            return Path(path)

        if self._imagegrab:
            self._imagegrab.grab().save(path, "PNG")
            return Path(path)

        return Path(path)

    # ── Input ─────────────────────────────────────────────────────────────────

    def click(self, x: int, y: int, button: str = "left"):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        if button == "right":
            self._pyautogui.rightClick(x, y)
        elif button == "middle":
            self._pyautogui.middleClick(x, y)
        else:
            self._pyautogui.click(x, y)

    def double_click(self, x: int, y: int):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        self._pyautogui.doubleClick(x, y)

    def hotkey(self, *keys):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        self._pyautogui.hotkey(*keys)

    def press_key(self, key: str):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        key_map = {
            "back": "backspace", "home": "win", "enter": "enter",
            "return": "enter", "escape": "escape", "esc": "escape",
            "tab": "tab", "delete": "delete", "space": "space",
        }
        self._pyautogui.press(key_map.get(key.lower(), key.lower()))

    def type_text(self, text: str, use_clipboard: bool = True) -> bool:
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        if use_clipboard:
            try:
                import pyperclip
                pyperclip.copy(text)
                time.sleep(0.15)
                self._pyautogui.hotkey("ctrl", "v")
                return True
            except Exception:
                pass
        self._pyautogui.write(text, interval=0.02)
        return True

    def scroll(self, clicks: int, x: int = None, y: int = None):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        self._pyautogui.scroll(clicks, x=x, y=y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
        if not self._pyautogui:
            raise RuntimeError("pyautogui not available")
        if abs(y2 - y1) > abs(x2 - x1) * 2:
            self._pyautogui.scroll((y1 - y2) // 50, x=x1, y=y1)
        else:
            self._pyautogui.moveTo(x1, y1, duration=0.05)
            self._pyautogui.drag(x2 - x1, y2 - y1, duration=duration_ms / 1000.0)

    # ── App launch ────────────────────────────────────────────────────────────

    def resolve_app(self, app_name: str) -> str:
        key = app_name.lower().strip()
        if key in APP_ALIASES:
            path = APP_ALIASES[key]
            if os.path.exists(path) or path.endswith(".exe"):
                return path

        ps_find = (
            f"$dirs = @('$env:LOCALAPPDATA','$env:PROGRAMFILES',"
            f"'$env:ProgramFiles(x86)','$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs'); "
            f"Get-ChildItem -Path $dirs -Recurse -Filter '*{key}*.exe' "
            f"-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_find],
            capture_output=True, text=True, timeout=15,
        )
        found = res.stdout.strip()
        if found and os.path.exists(found):
            APP_ALIASES[key] = found
            return found

        return f"{app_name}.exe" if not app_name.endswith(".exe") else app_name

    def open_app(self, app_name: str, path: str = None):
        exe = self.resolve_app(app_name)
        print(f"[Desktop] Launching '{exe}'" + (f" arg={path}" if path else ""))

        si = subprocess.STARTUPINFO()
        si.lpDesktop = r"WinSta0\Default"

        try:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass

        try:
            if path:
                folder_arg = path.strip("'\"").replace("/", "\\")
                subprocess.Popen([exe, folder_arg], startupinfo=si)
            else:
                subprocess.Popen([exe], startupinfo=si)
        except Exception as e:
            print(f"[Desktop] Direct launch failed ({e}), trying shell...")
            if path:
                folder_arg = path.strip("'\"").replace("/", "\\")
                subprocess.Popen(f'start "" "{exe}" "{folder_arg}"', shell=True, startupinfo=si)
            else:
                subprocess.Popen(f'start "" "{exe}"', shell=True, startupinfo=si)

        time.sleep(3.0)
        self.focus_window(app_name)

    def run_powershell(self, script: str) -> str:
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=30,
            )
            return res.stdout.strip()
        except Exception as e:
            return f"Error: {e}"

    def run_command(self, command: str) -> str:
        dangerous = ["format", "fdisk", "del /s", "rmdir /s", "shutdown /f", "diskpart"]
        if any(d in command.lower() for d in dangerous):
            return f"BLOCKED: dangerous command: {command}"
        try:
            res = subprocess.run(
                ["cmd", "/c", command],
                capture_output=True, text=True, timeout=30,
            )
            out = res.stdout
            if res.stderr:
                out += f"\n{res.stderr}"
            return out.strip()
        except Exception as e:
            return f"Error: {e}"

    def find_installed_programs(self, query: str = "") -> list[str]:
        programs = []
        paths = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ]
        for reg_path in paths:
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, i)) as subkey:
                                name, _ = winreg.QueryValueEx(subkey, "DisplayName")
                                if not query or query.lower() in name.lower():
                                    programs.append(name)
                        except (OSError, ValueError):
                            continue
            except (OSError, PermissionError):
                continue
        return sorted(set(programs))
