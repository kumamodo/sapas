# # sapas/__init__.py

from sapas.core.action_item import ActionItem
from sapas.core.test_item import TestItem
from sapas.core.base_item import BaseItem
from sapas.modules.message import Message
from sapas.modules.log import info, warn, error
from sapas.runtime.runtime import ctx
from sapas.core.builtins import sleep, ping, prompt
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Let the IDE recognize the types of sapas.link, sapas.var, and sapas.measure.
    from argparse import Namespace
    from .runtime.connection_manager import ConnectionManager
    from .runtime.runtime import VarProxy
    from .core.measure_proxy import MeasureProxy
    from .instruments.power_supply.base import BasePowerSupply
    from .instruments.base import BaseInstrument
    link: ConnectionManager
    var: VarProxy
    measure: MeasureProxy
    psu: Any
    args: Any

import sys

def param(*args, **kwargs):
    """
    Decorator to register custom parameter for a TestItem or ActionItem.
    Usage:
        @sapas.param("--my-param", type=str, help="Description")
        class MyTest(TestItem):
            ...
    """
    def decorator(cls):
        if not hasattr(cls, '_custom_args'):
            cls._custom_args = []
        # Store arguments at the beginning to maintain relative order if stacked
        cls._custom_args.insert(0, (args, kwargs))
        return cls
    return decorator

# Backward compatibility alias
arg = param


def fail(message: str = "Script invoked sapas.fail()"):
    """
    Aborts execution and marks the action item as failed (code 80, status FAIL).
    
    Usage in ActionItem scripts:
        sapas.fail("Target DUT is offline after timeout")
    """
    active_item = ctx.get("ACTIVE_ITEM")
    if active_item is not None and hasattr(active_item, "pResult"):
        warn("[WARNING] sapas.fail() was invoked inside a verify (TestItem). "
             "Consider using sapas.measure for test limit evaluation instead of forced exit.", tag="SAPAS")

    error(message)
    ctx.set('ERROR_DESCRIPTION', message)
    sys.exit(80)

def __getattr__(name):
    if name == "link":
        return ctx.link
    if name == "var":
        return ctx.var
    if name == "psu":
        return ctx.psu
    if name == "measure":
        try:
            active_item = ctx.get("ACTIVE_ITEM")
        except Exception:
            active_item = None
        if active_item is None:
            raise RuntimeError("No active TestItem running in execution context. Cannot access sapas.measure.")
        measure = getattr(active_item, "_measure_proxy", None)
        if measure is None:
            raise RuntimeError("The active item does not have a measure proxy. Only TestItem supports measurements.")
        return measure
    if name == "args":
        try:
            active_item = ctx.get("ACTIVE_ITEM")
        except Exception:
            active_item = None
        if active_item is None:
            raise RuntimeError("No active script running in execution context. Cannot access sapas.args.")
        return getattr(active_item, "args", None)
    if name in ("tag", "sapas_tag"):
        try:
            return ctx.get("CURRENT_SAPAS_TAG")
        except Exception:
            return None
    if name == "output_dir":
        from pathlib import Path
        try:
            active_item = ctx.get("ACTIVE_ITEM")
        except Exception:
            active_item = None
        if active_item is None:
            raise RuntimeError("No active script running in execution context. Cannot access sapas.output_dir.")
        item_folder = getattr(active_item, "outputFolder", None)
        if item_folder:
            return Path(item_folder)
        workspace_root = ctx.get("WORKSPACE_ROOT")
        item_args = getattr(active_item, "args", None)
        sn = getattr(item_args, "serialNumber", None) or ctx.get("SERIAL_NUMBER") or "UNKNOWN"
        ts = getattr(item_args, "timeStamp", None) or ctx.get("TIME_STAMP")
        if workspace_root and ts:
            out_dir = Path(workspace_root) / "output" / str(sn) / str(ts)
            out_dir.mkdir(parents=True, exist_ok=True)
            return out_dir
        raise RuntimeError("Output directory is not available yet in the current execution context.")
    if name == "BasePowerSupply":
        from .instruments.power_supply.base import BasePowerSupply
        return BasePowerSupply
    if name == "BaseInstrument":
        from .instruments.base import BaseInstrument
        return BaseInstrument
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")

__all__ = [
    "ctx", "link", "var", "measure", "psu", "args", "tag", "output_dir", "param", "arg",
    "TestItem", "ActionItem", "BaseItem", "Message",
    "BasePowerSupply", "BaseInstrument",
    "info", "warn", "error", "fail", "sleep", "ping"
]