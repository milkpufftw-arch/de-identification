from pathlib import Path
import subprocess
import sys
import unittest


SRC = Path(__file__).resolve().parents[1] / "src"


class ProcessLimitTests(unittest.TestCase):
    def run_python(self, code):
        return subprocess.run(
            [sys.executable, "-B", "-c", code], cwd=SRC, capture_output=True, timeout=15
        )

    def test_native_watchdog_exits_without_diagnostic_output(self):
        result = self.run_python(
            "from limits import pdf_operation\n"
            "import time\n"
            "with pdf_operation(0.15):\n"
            "    time.sleep(10)\n"
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr, b"")

    def test_nested_operations_preserve_outer_timeout(self):
        result = self.run_python(
            "from limits import pdf_operation\n"
            "import time\n"
            "with pdf_operation(2):\n"
            "    with pdf_operation(0.01):\n"
            "        time.sleep(0.05)\n"
            "time.sleep(0.05)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux RLIMIT_AS test")
    def test_linux_process_cannot_allocate_more_than_limit(self):
        result = self.run_python(
            "from limits import limit_process_memory, PROCESS_MEMORY_BYTES\n"
            "import mmap, resource\n"
            "limit_process_memory()\n"
            "assert resource.getrlimit(resource.RLIMIT_AS)[0] <= PROCESS_MEMORY_BYTES\n"
            "try:\n"
            "    mmap.mmap(-1, PROCESS_MEMORY_BYTES + 1)\n"
            "except OSError:\n"
            "    raise SystemExit(0)\n"
            "raise SystemExit(2)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(sys.platform == "win32", "Windows Job Object test")
    def test_windows_process_cannot_commit_more_than_limit(self):
        result = self.run_python(
            "from limits import limit_process_memory, PROCESS_MEMORY_BYTES\n"
            "from ctypes import WinDLL, c_size_t, c_void_p, c_ulong\n"
            "limit_process_memory()\n"
            "allocate = WinDLL('kernel32').VirtualAlloc\n"
            "allocate.argtypes = [c_void_p, c_size_t, c_ulong, c_ulong]\n"
            "allocate.restype = c_void_p\n"
            "assert not allocate(None, PROCESS_MEMORY_BYTES + 4096, 0x3000, 0x04)\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
