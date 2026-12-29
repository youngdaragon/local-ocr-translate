"""Memory of this PC, for the window's "this model is too big" note. Read from the driver and the system, no network."""
import ctypes
import glob
import os
import sys


def ram():
    """Bytes of RAM, 0 if unknown."""
    try:
        if sys.platform != "win32":
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")

        class Status(ctypes.Structure):  # MEMORYSTATUSEX
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                (n, ctypes.c_uint64) for n in ("total", "free", "page_total", "page_free", "virt_total", "virt_free", "ext")]
        s = Status(length=ctypes.sizeof(Status))
        return s.total if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else 0
    except (OSError, ValueError):
        return 0


def _nvidia():
    """All NVIDIA cards together (Ollama spreads a model over them), from the driver's own library (NVML)."""
    nvml = ctypes.CDLL("nvml.dll" if sys.platform == "win32" else "libnvidia-ml.so.1")
    if nvml.nvmlInit_v2():
        return 0

    class Memory(ctypes.Structure):  # nvmlMemory_t
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("total", "free", "used")]
    try:
        n, total = ctypes.c_uint(), 0
        nvml.nvmlDeviceGetCount_v2(ctypes.byref(n))
        for i in range(n.value):
            card, m = ctypes.c_void_p(), Memory()
            if not nvml.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(card)) and not nvml.nvmlDeviceGetMemoryInfo(card, ctypes.byref(m)):
                total += m.total
        return total
    finally:
        nvml.nvmlShutdown()


def _other():
    """The largest other card: amdgpu on Linux, what the display drivers wrote to the registry on Windows."""
    sizes = [0]
    if sys.platform != "win32":
        for path in glob.glob("/sys/class/drm/card*/device/mem_info_vram_total"):
            with open(path) as f:
                sizes.append(int(f.read()))
        return max(sizes)
    import winreg
    display = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display) as cards:
        for i in range(winreg.QueryInfoKey(cards)[0]):
            try:
                with winreg.OpenKey(cards, winreg.EnumKey(cards, i)) as card:
                    size = winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")[0]
            except OSError:  # "Properties" (no access), a card without the value
                continue
            if isinstance(size, int):
                sizes.append(size)
    return max(sizes)


_VRAM = (_nvidia, _other)


def vram():
    """Bytes of graphics memory, 0 if unknown or only the small part of the RAM a built-in card keeps."""
    for source in _VRAM:
        try:
            size = source()
        except (OSError, AttributeError, ValueError):  # no such driver, or one without these functions
            continue
        if size >= 2**30:
            return size
    return 0
