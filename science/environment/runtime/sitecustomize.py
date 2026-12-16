"""Keep the private replay inside its new folder and decline network access."""
import importlib.util
import os
from pathlib import Path
import sys

if "R05_ROOT" in os.environ:
    root = Path(os.environ["R05_ROOT"])
    real_root = Path(os.environ.get("R05_REAL_ROOT", str(root)))
    resolved_path = Path.resolve
    if root != real_root:
        def portable_resolve(self, strict=False):
            resolved = resolved_path(self, strict=strict)
            if resolved.is_relative_to(real_root):
                return root / resolved.relative_to(real_root)
            return resolved
        Path.resolve = portable_resolve
    original = Path(os.environ["R05_PARENT"]).resolve()
    user_dir = Path(os.environ["R05_USER_DIR"])
    original_home = Path.home()
    Path.home = classmethod(lambda cls: user_dir)
    shim = root / "portable/legacy/终审_R03/release/environment/sitecustomize.py"
    spec = importlib.util.spec_from_file_location("r05_certificate_support", shim)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def audit(event, args):
        if event in ("socket.connect", "socket.getaddrinfo") and os.environ.get("R05_NETWORK") == "disabled":
            raise PermissionError("Network access is disabled during the offline R05 run")
        if event != "open" or not isinstance(args[0], (str, bytes, os.PathLike)):
            return
        item = Path(os.fsdecode(args[0])).absolute()
        if item.is_relative_to(root) or item.is_relative_to(real_root):
            return
        if item.is_relative_to(original):
            raise PermissionError(f"Original project access is forbidden: {item.name}")
        if item.is_relative_to(original_home / "climada") or item.is_relative_to(original_home / ".local/share/cartopy"):
            raise PermissionError(f"User cache access is forbidden: {item.name}")

    sys.addaudithook(audit)

