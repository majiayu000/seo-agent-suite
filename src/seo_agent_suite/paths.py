"""Locate the suite checkout root and legacy scripts/ directory."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from threading import RLock

_INSTALL_DIRS = {"site-packages", "dist-packages"}
_COLLECTOR_LOAD_LOCK = RLock()


def package_dir() -> Path:
    return Path(__file__).resolve().parent


def _is_installed_package(package: Path) -> bool:
    parent = package.parent
    # pip --target installs the same wheel metadata into a user-named directory.
    return parent.name in _INSTALL_DIRS or any(
        (entry / "METADATA").is_file()
        for entry in parent.glob("seo_agent_suite-*.dist-info")
    )


def suite_root() -> Path:
    """Return the repository / plugin root that contains skills/ and scripts/.

    Standard installations report their own package parent. In a
    src layout, use that checkout even if its collector bundle is incomplete.
    Other layouts may locate their suite root using the collector marker.
    """
    here = package_dir()
    # An installed package can live inside another checkout (e.g. its .venv).
    if _is_installed_package(here):
        return here.parent
    if here.parent.name == "src":
        return here.parent.parent
    for candidate in (here, *here.parents):
        marker = candidate / "scripts" / "repo_seo_baseline.py"
        if marker.is_file():
            return candidate
    return here.parent


def scripts_dir() -> Path:
    package = package_dir()
    # An active editable finder may point at some other checkout's scripts.
    # Only a bundle alongside this package or this checkout's scripts is ours.
    bundled = package / "collectors"
    if bundled.is_dir():
        return bundled
    root = suite_root()
    path = root / "scripts"
    # A top-level scripts package in site-packages is not our collector bundle.
    if _is_installed_package(package) or not path.is_dir():
        raise FileNotFoundError(
            f"SEO Agent Suite scripts/ not found under {root}. "
            "Run from a source checkout or install the package editable "
            "(`pip install -e .`) so scripts remain next to the package."
        )
    return path


def ensure_scripts_on_path() -> Path:
    """Put scripts/ on sys.path so legacy modules (public_http, …) import."""
    path = scripts_dir()
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)
    return path


def load_script(name: str):
    """Load a legacy script module by filename (e.g. site_meta_audit.py).

    Uses the script's natural module name (`public_http`, `site_meta_audit`, …)
    so CLI, tests, and `import public_http` inside scripts share one module
    identity. Re-loading under a second name would break HTTP mocks.
    """
    # Keep a second caller from returning the module while its body is running.
    with _COLLECTOR_LOAD_LOCK:
        return _load_script(name)


def _load_script(name: str):
    ensure_scripts_on_path()
    path = scripts_dir() / name
    if not path.is_file():
        raise FileNotFoundError(f"missing script: {path}")
    mod_name = path.stem
    missing = object()
    existing = sys.modules.get(mod_name, missing)
    if getattr(existing, "__file__", None):
        existing_path = Path(existing.__file__).resolve()
        if existing_path == path.resolve():
            return existing
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        # Publish during execution for normal import identity, but only cache
        # a successfully initialized collector across requests.
        if existing is missing:
            sys.modules.pop(mod_name, None)
        else:
            sys.modules[mod_name] = existing
        raise
    return module
