"""Import the integration's protocol modules without Home Assistant."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types

SRC = Path(__file__).resolve().parents[1] / "custom_components" / "xiaomi_mosquito"


def load() -> types.ModuleType:
    """Return a package exposing const, crypto, mibeacon, ble and cloud."""
    name = "wx08zm"
    if name in sys.modules:
        return sys.modules[name]
    package = types.ModuleType(name)
    package.__path__ = [str(SRC)]  # type: ignore[attr-defined]
    sys.modules[name] = package
    for mod in ("const", "crypto", "mibeacon", "ble", "cloud"):
        spec = importlib.util.spec_from_file_location(f"{name}.{mod}", SRC / f"{mod}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[f"{name}.{mod}"] = module
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        setattr(package, mod, module)
    return package
