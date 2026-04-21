from __future__ import annotations

import functools
import platform
import subprocess
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version

import psutil


@dataclass(frozen=True, slots=True)
class DeviceProfile:
    chip: str
    ram_gb: float
    available_ram_gb: float
    macos_version: str
    mlx_version: str


@functools.cache
def _chip_name() -> str:
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
        ).strip()
        return out or platform.processor() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        return platform.processor() or "unknown"


@functools.cache
def _mlx_version() -> str:
    try:
        return version("mlx")
    except PackageNotFoundError:
        return "unknown"


@functools.cache
def _macos_version() -> str:
    return platform.mac_ver()[0] or "unknown"


def profile_device() -> DeviceProfile:
    vm = psutil.virtual_memory()
    return DeviceProfile(
        chip=_chip_name(),
        ram_gb=round(vm.total / (1024**3), 2),
        available_ram_gb=round(vm.available / (1024**3), 2),
        macos_version=_macos_version(),
        mlx_version=_mlx_version(),
    )
