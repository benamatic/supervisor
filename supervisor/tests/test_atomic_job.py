import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows job-list process creation")
class AtomicJobTests(unittest.TestCase):
    def test_owner_death_before_resume_kills_suspended_child(self):
        with tempfile.TemporaryDirectory(prefix="atomic-job-test-") as tmp:
            root = Path(tmp)
            marker = root / "child.pid"
            helper = root / "helper.py"
            helper.write_text(
                "import ctypes,sys,time\nfrom ctypes import wintypes as w\nfrom pathlib import Path\n"
                "sys.path.insert(0,sys.argv[1])\nimport runner\n"
                "runner.k.GetProcessIdOfThread.argtypes=[w.HANDLE]\n"
                "runner.k.GetProcessIdOfThread.restype=w.DWORD\n"
                "def pause(thread):\n"
                "    Path(sys.argv[2]).write_text(str(runner.k.GetProcessIdOfThread(thread)))\n"
                "    time.sleep(60)\n"
                "    raise RuntimeError('owner should have exited')\n"
                "runner.k.ResumeThread=pause\n"
                "with open(sys.argv[3],'wb') as out:\n"
                "    runner.OwnedProcess([sys.executable,'-c','print(123)'],cwd=sys.argv[4],"
                "stdin=-3,stdout=out,stderr=out)\n")
            proc = subprocess.Popen([sys.executable, "-B", str(helper), str(ROOT), str(marker),
                                     str(root / "out.log"), str(root)], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            pid = None
            child_handle = None
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            from ctypes import wintypes as w
            kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
            kernel.OpenProcess.restype = w.HANDLE
            kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
            kernel.WaitForSingleObject.restype = w.DWORD
            kernel.CloseHandle.argtypes = [w.HANDLE]
            kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and proc.poll() is None:
                    if marker.is_file() and marker.read_text().isdigit():
                        pid = int(marker.read_text())
                        break
                    time.sleep(.05)
                self.assertIsNotNone(pid, "Child was not created suspended")
                child_handle = kernel.OpenProcess(0x00100001, False, pid)
                self.assertTrue(child_handle, "Could not retain the exact suspended process handle")
                proc.kill()
                proc.wait(timeout=10)
                self.assertEqual(kernel.WaitForSingleObject(child_handle, 5000), 0,
                                 "Job did not terminate suspended process after owner death")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if child_handle:
                    if kernel.WaitForSingleObject(child_handle, 0) == 0x102:
                        kernel.TerminateProcess(child_handle, 1)
                    kernel.CloseHandle(child_handle)


if __name__ == "__main__":
    unittest.main()
