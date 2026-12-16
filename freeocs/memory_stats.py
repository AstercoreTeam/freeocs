# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""Lightweight process-tree and loaded-model memory statistics."""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from typing import Any

import httpx

_BROWSER_NAMES = ("chrome", "thorium", "msedge", "webview", "firefox")


def _win32_process_tree_memory(root_pid: int) -> tuple[int, int, int]:
    """Return ``(python_bytes, chromium_bytes, chromium_count)`` for *root_pid*."""
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi

    def working_set(pid: int) -> int:
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
        )
        if not handle:
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return 0
        try:
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            if psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            ):
                return int(counters.WorkingSetSize)
            return 0
        finally:
            kernel32.CloseHandle(handle)

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        return working_set(root_pid), 0, 0

    children: dict[int, list[tuple[int, str]]] = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                pid = int(entry.th32ProcessID)
                ppid = int(entry.th32ParentProcessID)
                exe = str(entry.szExeFile or "").lower()
                children.setdefault(ppid, []).append((pid, exe))
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)

    python_bytes = working_set(root_pid)
    chromium_bytes = 0
    chromium_count = 0

    visited = {root_pid}
    queue: deque[int] = deque([root_pid])
    while queue:
        parent = queue.popleft()
        for child_pid, exe in children.get(parent, ()):
            if child_pid in visited:
                continue
            visited.add(child_pid)
            queue.append(child_pid)
            mem = working_set(child_pid)
            if any(token in exe for token in _BROWSER_NAMES):
                chromium_bytes += mem
                chromium_count += 1
            else:
                python_bytes += mem

    return python_bytes, chromium_bytes, chromium_count


def _posix_self_memory() -> int:
    try:
        import resource

        rss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return rss if sys.platform == "darwin" else rss * 1024
    except Exception:
        return 0


_OLLAMA_BACKOFF_SECONDS = 15.0
_ollama_backoff_until = 0.0


def _loaded_models_memory() -> tuple[int, list[str]]:
    """Return ``(bytes, model_names)`` for active Ollama / CUDA models."""
    global _ollama_backoff_until
    total = 0
    names: list[str] = []

    torch_mod = sys.modules.get("torch")
    if torch_mod is not None:
        try:
            cuda = getattr(torch_mod, "cuda", None)
            if cuda is not None and cuda.is_available():
                total += int(cuda.memory_allocated())
        except Exception:
            pass

    now = time.monotonic()
    if now >= _ollama_backoff_until:
        try:
            from .model_inventory import ollama_endpoint

            endpoint = ollama_endpoint()
            response = httpx.get(f"{endpoint}/api/ps", timeout=0.35, trust_env=False)
            if response.status_code == 200:
                payload = response.json()
                for item in payload.get("models") or []:
                    name = str(item.get("name") or item.get("model") or "").strip()
                    size = int(item.get("size") or item.get("size_vram") or 0)
                    if size > 0:
                        total += size
                    if name:
                        names.append(name)
        except Exception:
            _ollama_backoff_until = now + _OLLAMA_BACKOFF_SECONDS

    return total, names


def collect_memory_stats(root_pid: int | None = None) -> dict[str, Any]:
    """Collect memory usage (in bytes) for Python, Chromium, and loaded models."""
    pid = int(root_pid or os.getpid())
    if sys.platform == "win32":
        python_bytes, chromium_bytes, chromium_count = _win32_process_tree_memory(pid)
    else:
        python_bytes = _posix_self_memory()
        chromium_bytes = 0
        chromium_count = 0

    models_bytes, model_names = _loaded_models_memory()
    return {
        "python_bytes": python_bytes,
        "chromium_bytes": chromium_bytes,
        "chromium_processes": chromium_count,
        "models_bytes": models_bytes,
        "model_names": model_names,
        "total_bytes": python_bytes + chromium_bytes + models_bytes,
    }


class MemoryMonitor:
    """Short-TTL cached memory snapshot for frequent UI polling."""

    def __init__(self, ttl_seconds: float = 3.0) -> None:
        self._ttl = max(0.5, float(ttl_seconds))
        self._lock = threading.Lock()
        self._cached_at = 0.0
        self._cached: dict[str, Any] | None = None

    def snapshot(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if (
                not force
                and self._cached is not None
                and (now - self._cached_at) < self._ttl
            ):
                return dict(self._cached)
        data = collect_memory_stats()
        with self._lock:
            self._cached = data
            self._cached_at = time.monotonic()
            return dict(data)
