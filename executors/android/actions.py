"""
executors/android/actions.py
============================
High-level compound actions combining ADB execution and vision-driven element matching.
Wraps AndroidNavigator for backward compatibility.
"""

import time
from executors.android.android_navigator import AndroidNavigator
from brain.vision import VisionClient


class AndroidExecutor:
    def __init__(self, adb_path: str = "d:/platform-tools/adb.exe",
                 epsilon_url: str = "http://127.0.0.1:8085",
                 vision_client: VisionClient = None):
        self.vision = vision_client or VisionClient()
        self.nav = AndroidNavigator(self.vision, adb_path)
        self.adb = self.nav.adb

    def open_app(self, package: str):
        self.nav.open_app(package)

    async def tap_semantic_element(self, target_description: str) -> bool:
        """Find and tap element using hybrid XML + vision approach."""
        return await self.nav.find_and_tap(target_description)

    def type_text(self, text: str):
        self.nav.type_text(text)
