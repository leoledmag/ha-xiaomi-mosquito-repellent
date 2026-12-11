"""Load the protocol modules without importing Home Assistant."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

PKG = "wx08zm"
SRC = Path(__file__).resolve().parents[1] / "custom_components" / "xiaomi_mosquito"

if PKG not in sys.modules:
    package = types.ModuleType(PKG)
    package.__path__ = [str(SRC)]  # type: ignore[attr-defined]
    sys.modules[PKG] = package
    for name in (
        "const",
        "crypto",
        "exceptions",
        "auth",
        "mibeacon",
        "timers",
        "ble",
        "cloud",
    ):
        spec = importlib.util.spec_from_file_location(f"{PKG}.{name}", SRC / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"{PKG}.{name}"] = module
        spec.loader.exec_module(module)  # type: ignore[union-attr]
