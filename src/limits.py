"""Process limits for the desktop PDF review entry point."""
from __future__ import annotations

from contextlib import contextmanager
import faulthandler
import os
import sys
from threading import RLock

PDF_OPERATION_SECONDS = 180
PROCESS_MEMORY_BYTES = 1536 * 1024 * 1024
_operation_lock = RLock()
_operation_depth = 0


@contextmanager
def pdf_operation(timeout: float = PDF_OPERATION_SECONDS):
    """Abort a stuck native parser without writing its traceback to disk."""
    global _operation_depth
    with _operation_lock:
        if _operation_depth:
            yield
            return
        with open(os.devnull, "wb") as sink:
            faulthandler.dump_traceback_later(timeout, file=sink, exit=True)
            _operation_depth = 1
            try:
                yield
            finally:
                faulthandler.cancel_dump_traceback_later()
                _operation_depth = 0


def limit_process_memory() -> None:
    """Fail startup if the host cannot apply its process memory limit."""
    if sys.platform == "win32":
        _limit_windows_memory()
    elif sys.platform.startswith("linux"):
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        target = min(
            value for value in (soft, hard, PROCESS_MEMORY_BYTES)
            if value != resource.RLIM_INFINITY
        )
        resource.setrlimit(resource.RLIMIT_AS, (target, hard))
    else:
        raise RuntimeError("這個作業系統未提供已設定的記憶體限制。")


def _limit_windows_memory() -> None:
    from ctypes import Structure, WinDLL, byref, c_size_t, c_uint64, c_void_p, sizeof
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LARGE_INTEGER, LPCWSTR

    class BasicLimits(Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", LARGE_INTEGER),
            ("PerJobUserTimeLimit", LARGE_INTEGER),
            ("LimitFlags", DWORD),
            ("MinimumWorkingSetSize", c_size_t),
            ("MaximumWorkingSetSize", c_size_t),
            ("ActiveProcessLimit", DWORD),
            ("Affinity", c_size_t),
            ("PriorityClass", DWORD),
            ("SchedulingClass", DWORD),
        ]

    class IoCounters(Structure):
        _fields_ = [
            (field, c_uint64)
            for field in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )
        ]

    class ExtendedLimits(Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", c_size_t),
            ("JobMemoryLimit", c_size_t),
            ("PeakProcessMemoryUsed", c_size_t),
            ("PeakJobMemoryUsed", c_size_t),
        ]

    kernel = WinDLL("kernel32", use_last_error=True)
    create_job = kernel.CreateJobObjectW
    create_job.argtypes = [c_void_p, LPCWSTR]
    create_job.restype = HANDLE
    set_limits = kernel.SetInformationJobObject
    set_limits.argtypes = [HANDLE, DWORD, c_void_p, DWORD]
    set_limits.restype = BOOL
    assign_process = kernel.AssignProcessToJobObject
    assign_process.argtypes = [HANDLE, HANDLE]
    assign_process.restype = BOOL
    current_process = kernel.GetCurrentProcess
    current_process.argtypes = []
    current_process.restype = HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [HANDLE]
    close_handle.restype = BOOL

    job = create_job(None, None)
    if not job:
        raise RuntimeError("無法建立 Windows 記憶體限制。")
    try:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x00000100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        limits.ProcessMemoryLimit = PROCESS_MEMORY_BYTES
        info_class = 9  # JobObjectExtendedLimitInformation
        if not set_limits(job, info_class, byref(limits), sizeof(limits)) or not assign_process(
            job, current_process()
        ):
            raise RuntimeError("無法套用 Windows 記憶體限制。")
    finally:
        # The job remains active until its associated process exits.
        close_handle(job)
