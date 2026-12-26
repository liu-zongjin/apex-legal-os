"""Best-effort focus handoff after the desktop app claims a prefilled task."""

import ctypes
import logging
import os
import subprocess
import sys
import threading


# AppKit addresses an existing instance without launching an app, sending Apple
# events, inspecting its windows or requiring Accessibility permission.
_ACTIVATE_MAC = """
function run(argv) {
    ObjC.import('AppKit');
    const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(argv[0]);
    // JXA can expose NSUInteger as a string.
    if (Number(apps.count) !== 1) return;
    const front = $.NSWorkspace.sharedWorkspace.frontmostApplication;
    if (ObjC.unwrap(front.bundleIdentifier) !== 'com.tencent.workbuddy.mac') return;
    apps.objectAtIndex(0).activateWithOptions(Number($.NSApplicationActivateIgnoringOtherApps));
}
"""


def _windows_api():
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = ctypes.c_void_p
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    user.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    return user


def _pid(user, window):
    pid = ctypes.c_uint32()
    if window:
        user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def _stella_window(user, window):
    pid = _pid(user, window)
    title = ctypes.create_unicode_buffer(64)
    if pid and user.GetWindowTextW(window, title, len(title)):
        if title.value.startswith(("法律操作系统", "WorkBuddy 任务中心", "AI 扩展任务中心", "AI扩展任务中心")):
            return {"hwnd": window, "pid": pid}
    return None


def return_target():
    """Capture before the URL handoff. Never take a target from the client."""
    if sys.platform == "darwin":
        if os.environ.get("STELLA_WORKBUDDY_PRIVATE_AGENT") == "1":
            return {"bundle": "com.liuzongjin.legalkb.native"}
        if os.environ.get("STELLA_WORKBUDDY_LAUNCHER", "").endswith(".app"):
            return {"bundle": "com.stella.source.native"}
    if sys.platform == "win32" and os.environ.get("STELLA_SOURCE_BROWSER_MODE") == "1":
        try:
            user = _windows_api()
            return _stella_window(user, user.GetForegroundWindow())
        except OSError:
            logging.getLogger(__name__).warning("无法识别 Stella 浏览器窗口。")
    return None


def _activate(target):
    try:
        if sys.platform == "darwin" and target == return_target():
            subprocess.run(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", _ACTIVATE_MAC, target["bundle"]],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=3, check=True,
            )
        elif sys.platform == "win32" and target.get("hwnd"):
            import psutil

            user = _windows_api()
            if target != _stella_window(user, target["hwnd"]):
                return
            front = user.GetForegroundWindow()
            pid = _pid(user, front)
            try:
                if pid and psutil.Process(pid).name().lower() == "workbuddy.exe" and user.GetForegroundWindow() == front:
                    # Respect Windows foreground-lock policy. Do not simulate
                    # keystrokes or launch a second browser tab if denied.
                    user.SetForegroundWindow(target["hwnd"])
            except psutil.Error:
                return  # The foreground process exited or cannot be identified.
    except (OSError, subprocess.SubprocessError):
        logging.getLogger(__name__).warning("未能自动切回 Stella，可手动切回查看任务。")


def return_to_stella(target):
    """Do not hold up delivery to WorkBuddy while the OS changes focus."""
    if target:
        try:
            threading.Thread(target=_activate, args=(target,), daemon=True, name="workbuddy-return").start()
        except RuntimeError:
            logging.getLogger(__name__).warning("无法启动切回 Stella 的操作。")
