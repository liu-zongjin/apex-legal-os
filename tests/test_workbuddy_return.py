"""OS focus tests use simulated workspaces and no desktop applications."""

import ctypes
import os
import shutil
import subprocess
import unittest
from unittest.mock import Mock, patch

import psutil

from backend import workbuddy_return as handoff


class WorkBuddyReturnTests(unittest.TestCase):
    @patch.object(handoff.sys, "platform", "darwin")
    @patch.dict(os.environ, {}, clear=True)
    @patch.object(handoff.subprocess, "run")
    def test_only_matching_mac_distribution(self, run):
        self.assertIsNone(handoff.return_target())
        os.environ["STELLA_WORKBUDDY_LAUNCHER"] = "/Applications/Stella Source.app"
        source = handoff.return_target()
        handoff._activate(source)
        self.assertEqual(run.call_args.args[0][-1], "com.stella.source.native")
        run.reset_mock()
        del os.environ["STELLA_WORKBUDDY_LAUNCHER"]
        os.environ["STELLA_WORKBUDDY_PRIVATE_AGENT"] = "1"
        handoff._activate(source)
        handoff._activate({"bundle": "other"})
        run.assert_not_called()
        run.side_effect = subprocess.TimeoutExpired("osascript", 3)
        with self.assertLogs(handoff.__name__, level="WARNING"):
            handoff._activate(handoff.return_target())
        self.assertEqual(run.call_args.args[0][-1], "com.liuzongjin.legalkb.native")

    @unittest.skipUnless(shutil.which("node"), "requires a JavaScript interpreter")
    def test_only_workbuddy_can_yield_to_one_running_mac_instance(self):
        # Supply a fake AppKit bridge, even on macOS.
        subprocess.run(["node", "-e", handoff._ACTIVATE_MAC + """
            const assert = require('node:assert');
            const ObjC = {import(){}, unwrap:x=>x};
            let calls = 0;
            const apps = {count:1, objectAtIndex(){ return {activateWithOptions(){ calls++; }}; }};
            const front = {bundleIdentifier:'unrelated'};
            const $ = {
                NSRunningApplication:{runningApplicationsWithBundleIdentifier:()=>apps},
                NSWorkspace:{sharedWorkspace:{frontmostApplication:front}}
            };
            run(['stella']);
            front.bundleIdentifier = 'com.tencent.workbuddy.mac';
            for (const n of [0,2]) { apps.count = n; run(['stella']); }
            assert.equal(calls,0);
            apps.count = '1';
            run(['stella']);
            assert.equal(calls,1);
        """], check=True, timeout=5)

    @patch.object(handoff.sys, "platform", "win32")
    @patch.dict(os.environ, {"STELLA_SOURCE_BROWSER_MODE": "1"})
    @patch.object(handoff, "_windows_api")
    @patch.object(psutil, "Process")
    def test_original_browser_window_only_while_workbuddy_is_active(self, process, api):
        browser, buddy = 2 ** 34 + 10, 30
        windows = {browser: (11, "法律操作系统 - Microsoft Edge"), buddy: (22, "WorkBuddy")}

        def get_pid(hwnd, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_uint32))[0] = windows[hwnd][0]

        def get_text(hwnd, out, _):
            out.value = windows[hwnd][1]
            return len(out.value)

        user = api.return_value
        user.GetWindowThreadProcessId.side_effect = get_pid
        user.GetWindowTextW.side_effect = get_text
        user.GetForegroundWindow.return_value = browser
        target = handoff.return_target()
        self.assertEqual(target, {"hwnd": browser, "pid": 11})
        user.GetForegroundWindow.return_value = buddy
        self.assertIsNone(handoff.return_target())
        process.return_value.name.return_value = "unrelated.exe"
        handoff._activate(target)
        process.return_value.name.return_value = "WorkBuddy.exe"
        windows[browser] = (11, "other tab")
        handoff._activate(target)
        windows[browser] = (33, "法律操作系统 - Microsoft Edge")
        handoff._activate(target)
        user.SetForegroundWindow.assert_not_called()
        windows[browser] = (11, "法律操作系统 - Microsoft Edge")
        handoff._activate(target)
        process.assert_called_with(22)
        user.SetForegroundWindow.assert_called_once_with(browser)

    def test_no_target_no_thread(self):
        with patch.object(handoff.threading, "Thread") as thread:
            handoff.return_to_stella(None)
            thread.assert_not_called()
            handoff.return_to_stella({"hwnd": 1234, "pid": 1})
            thread.return_value.start.assert_called_once_with()
