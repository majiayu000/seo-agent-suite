#!/usr/bin/env python3
"""Collect repo/package SEO evidence for open-source projects."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import stat
import string
import subprocess
import sys
import urllib.parse
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import public_http
from public_http import (  # noqa: E402
    PinnedHTTPConnection,
    PinnedHTTPSConnection,
    connect_endpoint,
    http_check,
    request_public_url_once,
    validate_public_http_url,
)
from site_meta_audit import crawl_resource_checks  # noqa: E402

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python <3.11 fallback
    tomllib = None


# cwd does not override selectors exported by Git hooks or a caller using
# another index/worktree. Let Git discover these paths from the audited root.
_CHECKOUT_SELECTORS = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE", "GIT_PREFIX",
    "GIT_NAMESPACE",
}


def run_cmd(args: list[str], cwd: Path | None = None, timeout: int = 20) -> dict:
    if not shutil.which(args[0]):
        return {"status": "skipped", "reason": f"{args[0]} not found"}
    child_options = {}
    if cwd is not None and args[0] in {"git", "gh"}:
        ignored = _CHECKOUT_SELECTORS | ({"GH_REPO"} if args[0] == "gh" else set())
        child_options["env"] = {k: v for k, v in os.environ.items() if k not in ignored}
    try:
        result = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            text=True,
            encoding="utf-8",
            errors="strict",
            capture_output=True,
            timeout=timeout,
            check=False,
            **child_options,
        )
    except subprocess.TimeoutExpired:
        return {"status": "error", "reason": "timeout", "command": args}
    except UnicodeDecodeError:
        return {"status": "error", "reason": "decode_error", "command": args}
    except OSError:
        return {"status": "error", "reason": "execution_error", "command": args}

    return {
        "status": "ok" if result.returncode == 0 else "error",
        "returncode": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
        "command": args,
    }


def finite_json_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number must be finite")
    return number


class InputTooLargeError(ValueError):
    """A direct collector input failed the optional per-file byte admission."""


def read_input_text(path: Path, max_input_bytes: int | None = None, *, errors: str = "strict",
                    preserve_newlines: bool = False) -> str:
    if max_input_bytes is None:
        if preserve_newlines:
            with path.open("r", encoding="utf-8", errors=errors, newline="") as stream:
                return stream.read()
        return path.read_text(encoding="utf-8", errors=errors)
    if isinstance(max_input_bytes, bool) or not isinstance(max_input_bytes, int) or max_input_bytes < 0:
        raise ValueError("max_input_bytes must be a nonnegative integer or None")
    data = bytearray()
    # Unbuffered bounded reads avoid reading an unadmitted suffix into a buffer.
    # One lookahead byte distinguishes exact EOF from an oversized input.
    with path.open("rb", buffering=0) as stream:
        while len(data) <= max_input_bytes:
            chunk = stream.read(min(65536, max_input_bytes + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
    if len(data) > max_input_bytes:
        raise InputTooLargeError(f"input exceeds max-input-bytes ({max_input_bytes} bytes)")
    text = data.decode("utf-8", errors=errors)
    return text if preserve_newlines else text.replace("\r\n", "\n").replace("\r", "\n")


def nonnegative_input_bytes(value: str) -> int:
    try:
        result = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a nonnegative integer") from None
    if result < 0:
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    return result


def read_json(path: Path, max_input_bytes: int | None = None) -> tuple[dict | None, dict | None]:
    try:
        data = json.loads(
            # npm accepts one UTF-8 stream signature. Count its bytes before decoding.
            read_input_text(path, max_input_bytes).removeprefix("\ufeff"),
            parse_float=finite_json_number,
            parse_constant=finite_json_number,
        )
    except InputTooLargeError as exc:
        return None, {"status": "error", "path": str(path), "reason_code": "input_too_large", "reason": str(exc)}
    except UnicodeDecodeError as exc:
        return None, {"status": "error", "path": str(path), "reason": f"invalid UTF-8: {exc}"}
    except OSError as exc:
        return None, {"status": "error", "path": str(path), "reason": str(exc)}
    except json.JSONDecodeError as exc:
        return None, {"status": "error", "path": str(path), "reason": f"invalid JSON: {exc}"}
    except (ValueError, RecursionError):
        return None, {"status": "error", "path": str(path), "reason": "JSON value exceeds supported numeric or nesting limits"}
    if not isinstance(data, dict):
        return None, {"status": "error", "path": str(path), "reason": "JSON root must be an object"}
    return data, None


def read_toml(path: Path, max_input_bytes: int | None = None) -> tuple[dict | None, dict | None]:
    if not tomllib:
        return None, {"status": "error", "path": str(path), "reason": "tomllib unavailable on Python <3.11"}
    try:
        # TOML permits LF and CRLF. Leave bare CR for the parser to reject.
        return tomllib.loads(read_input_text(path, max_input_bytes, preserve_newlines=True)), None
    except InputTooLargeError as exc:
        return None, {"status": "error", "path": str(path), "reason_code": "input_too_large", "reason": str(exc)}
    except UnicodeDecodeError as exc:
        return None, {"status": "error", "path": str(path), "reason": f"invalid UTF-8: {exc}"}
    except OSError as exc:
        return None, {"status": "error", "path": str(path), "reason": str(exc)}
    except tomllib.TOMLDecodeError as exc:
        return None, {"status": "error", "path": str(path), "reason": f"invalid TOML: {exc}"}
    except (ValueError, RecursionError):
        return None, {"status": "error", "path": str(path), "reason": "TOML value exceeds supported numeric or nesting limits"}


def redact_evidence(value: object) -> object:
    """Remove URL userinfo from manifest URLs and command diagnostics."""
    if isinstance(value, str):
        return re.sub(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'<>]+", lambda match: public_http.redact_url(match.group()), value)
    if isinstance(value, list):
        return [redact_evidence(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_evidence(item) for key, item in value.items()}
    return value


def normalize_homepage(value: object, *, strict: bool = False, label: str = "homepage") -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        if strict:
            raise ValueError(f"{label} must be a string containing an http(s) URL")
        return None
    value = value.strip()
    try:
        parsed = urllib.parse.urlparse(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("missing http(s) scheme or hostname")
        _ = parsed.port
        # A trailing slash can select a different document and changes relative links.
        # Only the origin-root slash is equivalent to an empty HTTP path.
        path = "" if parsed.path == "/" and not parsed.params else parsed.path
        return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, parsed.query, ""))
    except ValueError:
        if strict:
            raise ValueError(f"{label} must be an http(s) URL with a valid hostname and port: {public_http.redact_url(value)}") from None
        return None


def should_check_site_resources(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    registry_or_repo_hosts = {
        "github.com",
        "www.github.com",
        "npmjs.com",
        "www.npmjs.com",
        "crates.io",
        "www.crates.io",
        "lib.rs",
        "www.lib.rs",
        "pypi.org",
        "www.pypi.org",
    }
    # An explicit default port denotes the same origin. Strip only that port;
    # keep nondefault authorities distinct and leave the stored URL unchanged.
    authority = parsed.netloc.lower()
    if parsed.port is not None and parsed.port == {"http": 80, "https": 443}.get(parsed.scheme):
        authority = authority.rsplit(":", 1)[0]
    return authority not in registry_or_repo_hosts


def site_resource_checks(homepage: str) -> dict:
    page = http_check(homepage)
    checks = {"homepage": page}
    # Only a successful response establishes the destination. Keep the
    # requested homepage as the report key and replay input.
    surface = page["url"] if page.get("status") == "ok" and page.get("redirects") else homepage
    if should_check_site_resources(surface):
        resources = crawl_resource_checks(surface)
        for resource, key in (("robots", "robots_txt"), ("sitemap", "sitemap_xml")):
            candidates = resources[key]
            item = next((candidate for candidate in candidates if candidate["present"]), candidates[0])
            checks[resource] = dict(item)
            if not item["present"] and item.get("observation") != "not_configured":
                checks[resource]["status"] = "error"
            checks[resource]["candidates"] = candidates
        if "sitemap_discovery" in resources:
            checks["sitemap"]["sitemap_discovery"] = resources["sitemap_discovery"]
    else:
        skipped = {"status": "skipped", "reason": "registry or source-host URL, not a project site"}
        checks["robots"] = skipped
        checks["sitemap"] = skipped
    return checks


def registry_name_error(name: object, registry: str, path: str) -> dict | None:
    if registry == "npm":
        valid = (
            isinstance(name, str)
            and len(name) <= 214
            and not name.startswith((".", "_"))
            and re.fullmatch(r"(?:@[A-Za-z0-9._~'!()*-]+/)?[A-Za-z0-9_~'!()*-][A-Za-z0-9._~'!()*-]*", name) is not None
        )
    else:
        valid = isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name) is not None
    if valid:
        return None
    return {"status": "error", "path": path, "reason": f"invalid {registry} package name"}


def validate_toml_evidence(manifest: dict, table: str, errors: list[dict]) -> None:
    """Reject unsupported exported values without discarding valid sibling fields."""
    def validate_field(container: dict, field: str, location: str, *, expected: type | None = None) -> None:
        try:
            json.dumps(container[field], allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            detail = (
                "contains a TOML date/time value" if isinstance(exc, TypeError)
                else "contains a non-finite number" if isinstance(exc, ValueError)
                else "exceeds supported nesting limits"
            )
        else:
            if expected is None or container[field] is None or isinstance(container[field], expected):
                return
            detail = "must be a TOML table" if expected is dict else "must be a string"
        reason = f"{location} {detail}"
        errors.append({"status": "error", "path": manifest["path"], "reason": reason})
        container[field] = None
        manifest.update({"status": "error", "reason": reason})

    for field, value in list(manifest.items()):
        if table == "project" and field == "urls" and isinstance(value, dict):
            # URL labels are independent declarations. An unexportable sibling
            # cannot invalidate an otherwise usable Homepage.
            for label in value:
                validate_field(value, label, f"{table}.urls[{json.dumps(label)}]", expected=str)
        else:
            validate_field(manifest, field, f"{table}.{field}",
                           expected=dict if table == "project" and field == "urls" else None)


def npm_manifest_paths(root: Path, *, onerror: Callable[[OSError], None] | None = None) -> Iterator[Path]:
    """Enumerate project candidates without descending into installed dependencies."""
    if root.name == "node_modules":
        return
    for directory, children, files in os.walk(root, onerror=onerror):
        parent = Path(directory)
        children[:] = [name for name in children if name != "node_modules"]
        # A venv can be named anything or even share the project root. Only
        # prune its dependency installation tree, not other project sources.
        environment = None
        if parent.name.lower() == "lib":
            environment = parent.parent  # Windows: Lib/site-packages
        elif (parent.parent.name.lower() in {"lib", "lib64"}
              and re.fullmatch(r"(?:python|pypy)[0-9]+\.[0-9]+t?", parent.name)):
            environment = parent.parent.parent  # POSIX: lib/pythonX.Y/site-packages
        if (environment is not None and environment.is_relative_to(root)
                and (environment / "pyvenv.cfg").is_file()):
            children[:] = [name for name in children if os.path.normcase(name) != "site-packages"]
        for name in chain(children, files):
            if os.path.normcase(name) == "package.json":
                yield parent / name


def collect_manifests(root: Path, max_input_bytes: int | None = None) -> dict:
    manifests: dict[str, object] = {"npm": [], "cargo": None, "python": None, "errors": []}

    def record_scan_error(exc: OSError) -> None:
        directory = Path(exc.filename) if exc.filename is not None else root
        manifests["errors"].append({
            "status": "error", "path": str(directory.relative_to(root)),
            "reason_code": "manifest_discovery_error",
            "reason": "Cannot enumerate this directory for package.json candidates.",
        })

    for path in sorted(npm_manifest_paths(root, onerror=record_scan_error)):
        relative = path.relative_to(root)
        data, json_error = read_json(path, max_input_bytes)
        if json_error:
            manifests["errors"].append({**json_error, "path": str(relative)})
            continue
        name_error = (
            registry_name_error(data["name"], "npm", str(relative)) if "name" in data else None
        )
        private = data.get("private", False)
        manifest = {
            "path": str(relative),
            "name": data.get("name"),
            "version": data.get("version"),
            "private": private if type(private) is bool else None,
            "description": data.get("description"),
            "homepage": data.get("homepage"),
            "repository": data.get("repository"),
            "keywords": data.get("keywords"),
            "publishConfig": data.get("publishConfig"),
        }
        if name_error:
            manifests["errors"].append(name_error)
            manifest.update({"status": "error", "reason": name_error["reason"]})
        manifests["npm"].append(manifest)

    cargo = root / "Cargo.toml"
    cargo_data = None
    if cargo.exists():
        cargo_data, cargo_error = read_toml(cargo, max_input_bytes)
        if cargo_error:
            manifests["errors"].append({**cargo_error, "path": str(cargo.relative_to(root))})
            manifests["cargo"] = {"path": "Cargo.toml", "status": "error", "reason": cargo_error["reason"]}
    if cargo_data is not None:
        package = cargo_data.get("package", {})
        if not isinstance(package, dict):
            error = {"path": "Cargo.toml", "status": "error", "reason": "package must be a TOML table"}
            manifests["errors"].append(error)
            manifests["cargo"] = error
        else:
            name_error = registry_name_error(package["name"], "cargo", "Cargo.toml") if "name" in package else None
            manifests["cargo"] = {
                "path": "Cargo.toml",
                "name": package.get("name"),
                "version": package.get("version"),
                "publish": package.get("publish"),
                "description": package.get("description"),
                "homepage": package.get("homepage"),
                "repository": package.get("repository"),
                "readme": package.get("readme"),
                "keywords": package.get("keywords"),
                "categories": package.get("categories"),
            }
            if name_error:
                manifests["errors"].append(name_error)
                manifests["cargo"].update({"status": "error", "reason": name_error["reason"]})
            validate_toml_evidence(manifests["cargo"], "package", manifests["errors"])

    workspace = cargo_data.get("workspace") if cargo_data else None
    if cargo_data is not None and "workspace" not in cargo_data:
        # A selected member can inherit from a workspace outside --root.
        # Do not ask Cargo to discover that other workspace. Keep the raw
        # declarations and mark the unresolved fields rather than interpreting
        # an inheritance table as a literal homepage or a registry setting.
        cargo_manifest = manifests["cargo"]
        inherited_fields = []
        for field in ("version", "publish", "description", "homepage",
                      "repository", "readme", "keywords", "categories"):
            value = cargo_manifest.get(field)
            if isinstance(value, dict) and len(value) == 1 and value.get("workspace") is True:
                inherited_fields.append(field)
        if inherited_fields:
            cargo_manifest["workspace_inherited_fields"] = sorted(inherited_fields)
    if isinstance(workspace, dict) and (workspace.get("members") or cargo_data.get("package")):
        metadata = run_cmd(["cargo", "metadata", "--no-deps", "--format-version", "1", "--locked", "--offline"], cwd=root)
        manifests["cargo_members"] = []
        try:
            if metadata.get("status") != "ok":
                raise ValueError("cargo metadata unavailable or failed")
            data = json.loads(metadata.get("stdout", ""))
            if not isinstance(data, dict) or not isinstance(data.get("workspace_members"), list) or not isinstance(data.get("packages"), list):
                raise ValueError("invalid cargo metadata")
            for package in data["packages"]:
                if not isinstance(package, dict) or package.get("id") not in data["workspace_members"]:
                    continue
                path = Path(package["manifest_path"])
                manifest = {field: package.get(field) for field in (
                    "name", "version", "description", "homepage", "repository", "readme", "keywords", "categories", "publish"
                )}
                manifest["path"] = str(path.relative_to(root))
                name_error = registry_name_error(manifest["name"], "cargo", manifest["path"])
                if name_error:
                    manifests["errors"].append(name_error)
                    manifest.update({"status": "error", "reason": name_error["reason"]})
                if path == cargo:
                    manifests["cargo"] = manifest
                else:
                    manifests["cargo_members"].append(manifest)
        except (ValueError, KeyError, TypeError):
            manifests["errors"].append({"status": "error", "path": "Cargo.toml", "reason": "cannot collect Cargo workspace members", "detail": redact_evidence(metadata)})

    pyproject = root / "pyproject.toml"
    pyproject_data = None
    if pyproject.exists():
        pyproject_data, pyproject_error = read_toml(pyproject, max_input_bytes)
        if pyproject_error:
            manifests["errors"].append({**pyproject_error, "path": str(pyproject.relative_to(root))})
            manifests["python"] = {"path": "pyproject.toml", "status": "error", "reason": pyproject_error["reason"]}
    if pyproject_data is not None:
        project = pyproject_data.get("project", {})
        if not isinstance(project, dict):
            error = {"path": "pyproject.toml", "status": "error", "reason": "project must be a TOML table"}
            manifests["errors"].append(error)
            manifests["python"] = error
        else:
            manifests["python"] = {
                "path": "pyproject.toml",
                "name": project.get("name"),
                "description": project.get("description"),
                "urls": project.get("urls"),
                "keywords": project.get("keywords"),
            }
            validate_toml_evidence(manifests["python"], "project", manifests["errors"])

    return manifests


def first_readme_heading(lines: list[str]) -> str | None:
    """Return stripped ATX source outside top-level fenced code.

    This bounded lexical check handles 0–3-space indentation, ATX levels 1–6,
    and backtick/tilde fences. It does not parse containers, Setext headings,
    HTML blocks, or inline Markdown, and preserves the original heading text.
    """
    fence_character = None
    fence_length = 0
    for line in lines:
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence_character is not None:
            if (
                fence
                and fence.group(1)[0] == fence_character
                and len(fence.group(1)) >= fence_length
                and not fence.group(2).strip(" \t")
            ):
                fence_character = None
            continue
        if fence:
            marker, info = fence.groups()
            if marker[0] == "~" or "`" not in info:
                fence_character = marker[0]
                fence_length = len(marker)
                continue
        if re.match(r"^ {0,3}#{1,6}(?:[ \t]|$)", line):
            return line.strip()
    return None


# Exclude common image assets by filename before opening README candidates.
# Keep extensionless, localized and less common text document names eligible.
_README_IMAGE_SUFFIXES = {
    ".avif", ".bmp", ".gif", ".heic", ".heif", ".ico", ".jpeg", ".jpg",
    ".jxl", ".png", ".svg", ".svgz", ".tif", ".tiff", ".webp",
}


_LICENSE_NAMES = ("license", "license.md", "copying", "license.txt", "copying.md", "copying.txt")
_COMMUNITY_NAMES = {
    "contributing": {"contributing.md", "contributing"},
    "code_of_conduct": {"code_of_conduct.md", "code_of_conduct"},
    "security": {"security.md", "security"},
    "support": {"support.md", "support"},
}


def _community_file_inventory(root: Path, *, readme_only: bool = False) -> tuple[dict, list[dict]]:
    """Discover supported candidates, retaining uncertainty from failed scans."""
    keys = ("readme",) if readme_only else ("readme", "license", *_COMMUNITY_NAMES)
    paths = {key: [] for key in keys}
    errors = []

    def record_error(path: Path, affected: list[str]) -> None:
        errors.append({"path": str(path.relative_to(root)), "checks": affected})

    for directory in (root, root / ".github", root / "docs"):
        eligible = [key for key in keys if key != "license" or directory == root]
        try:
            for path in directory.iterdir():
                name = path.name.lower()
                if name.startswith("readme") and path.suffix.lower() not in _README_IMAGE_SUFFIXES:
                    key = "readme"
                elif "license" in eligible and name in _LICENSE_NAMES:
                    key = "license"
                else:
                    key = next((key for key in eligible if name in _COMMUNITY_NAMES.get(key, ())), None)
                if key is None:
                    continue
                try:
                    info = path.stat()
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError:
                    record_error(path, [key])
                    continue
                if stat.S_ISREG(info.st_mode):
                    paths[key].append(str(path.relative_to(root)))
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            record_error(directory, eligible)
    for key, names in paths.items():
        if key == "license":
            names.sort(key=lambda name: (_LICENSE_NAMES.index(name.lower()), name))
        elif key == "readme":
            names.sort(key=Path)
        else:
            names.sort()
    errors.sort(key=lambda item: (item["path"], item["checks"]))
    return paths, errors


def readme_candidates(root: Path) -> list[Path]:
    """Discover README paths without opening or parsing their contents."""
    paths, _ = _community_file_inventory(root, readme_only=True)
    return [root / name for name in paths["readme"]]


def collect_readmes(root: Path, max_input_bytes: int | None = None, *, candidates: list[str] | None = None) -> list[dict]:
    readmes = []
    paths = readme_candidates(root) if candidates is None else [root / name for name in candidates]
    for path in paths:
        try:
            # Both read modes normalize CR and CRLF to LF. Other Unicode
            # separators remain part of the Markdown source line.
            lines = read_input_text(path, max_input_bytes, errors="replace").removeprefix("\ufeff").split("\n")
            if lines[-1] == "":
                lines.pop()  # Empty input or final line terminator, not an extra line.
        except InputTooLargeError as exc:
            readmes.append({"path": str(path.relative_to(root)), "status": "error", "reason_code": "input_too_large", "reason": str(exc)})
            continue
        except OSError:
            readmes.append({
                "path": str(path.relative_to(root)), "status": "error", "reason_code": "read_error",
                "reason": "README candidate was found, but its contents could not be read.",
            })
            continue
        first_non_empty = next((text for line in lines if (text := line.strip())), None)
        readmes.append(
            {
                "path": str(path.relative_to(root)),
                "line_count": len(lines),
                "first_heading": first_readme_heading(lines),
                "first_non_empty": first_non_empty,
            }
        )
    return readmes


def infer_homepages(manifests: dict) -> list[str]:
    urls: list[str] = []
    candidates = [manifests.get("cargo"), *manifests.get("cargo_members", []), *manifests.get("npm", [])]
    python = manifests.get("python")
    if isinstance(python, dict) and isinstance(python.get("urls"), dict):
        drop = str.maketrans("", "", string.punctuation + string.whitespace)
        candidates.extend(
            {"path": python["path"], "homepage": value}
            for label, value in python["urls"].items()
            if isinstance(label, str) and label.translate(drop).lower() == "homepage"
        )
    for item in candidates:
        if not isinstance(item, dict):
            continue
        if "homepage" in item.get("workspace_inherited_fields", []):
            continue  # Raw workspace inheritance is not a literal homepage URL.
        value = item.get("homepage")
        try:
            homepage = normalize_homepage(value, strict=True)
        except ValueError as exc:
            manifests["errors"].append({"status": "error", "path": item["path"], "reason": str(exc)})
            continue
        if homepage and homepage not in urls:
            urls.append(homepage)
    return urls


def decode_yaml_quoted_string(content: str) -> str:
    """Decode single-line YAML 1.2.2 section 5.7 escapes, not Python escapes."""
    escapes = {
        '0': '\0', 'a': '\a', 'b': '\b', 't': '\t', '\t': '\t',
        'n': '\n', 'v': '\v', 'f': '\f', 'r': '\r', 'e': '\x1b',
        ' ': ' ', '"': '"', '/': '/', '\\': '\\', 'N': '\x85',
        '_': '\xa0', 'L': '\u2028', 'P': '\u2029',
    }
    widths = {'x': 2, 'u': 4, 'U': 8}
    result = []
    index = 0
    while index < len(content):
        char = content[index]
        index += 1
        if char != '\\':
            result.append(char)
            continue
        if index == len(content):
            raise ValueError('invalid escape in double-quoted YAML scalar')
        escape = content[index]
        index += 1
        if escape in escapes:
            result.append(escapes[escape])
        elif escape in widths:
            width = widths[escape]
            digits = content[index:index + width]
            if len(digits) != width or re.fullmatch(r'[0-9a-fA-F]+', digits) is None:
                raise ValueError('invalid Unicode escape in double-quoted YAML scalar')
            codepoint = int(digits, 16)
            if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
                raise ValueError('invalid Unicode scalar value in double-quoted YAML scalar')
            result.append(chr(codepoint))
            index += width
        else:
            raise ValueError('unsupported escape in double-quoted YAML scalar')
    return ''.join(result)


def parse_scalar(value: str, *, sequence_item: bool = False) -> object:
    # YAML 1.2.2 §5.5: only ASCII space and tab separate inline tokens.
    value = value.strip(" \t")
    tag = None
    # Properties precede scalar content; quoted property/comment characters
    # remain literal text rather than participating in type classification.
    while match := re.match(r"(![^ \t]*|&[^ \t]+)(?:[ \t]+|$)", value):
        property_value = match.group(1)
        if property_value.startswith("!"):
            tag = property_value
        value = value[match.end():]
    # YAML 1.2 reserves @ and ` at the start of a plain scalar, including
    # after node properties. Quoting them or using them later is valid.
    if value.startswith(("@", "`")):
        raise ValueError("quote a discoverability value starting with a reserved YAML indicator")
    if tag is not None and tag not in {"!", "!!str", "!<tag:yaml.org,2002:str>"}:
        return None
    quoted_token = r'''("(?:[^"\\]|\\.)*"|'(?:[^']|'')*')'''
    if sequence_item and re.match(quoted_token + r"[ \t]*:(?:[ \t]|$)", value):
        return None  # A quoted mapping key, not a quoted scalar item.
    quoted = re.fullmatch(quoted_token + r"(?:[ \t]+#.*)?", value)
    if quoted:
        literal = quoted.group(1)
        content = literal[1:-1]
        return content.replace("''", "'") if literal.startswith("'") else decode_yaml_quoted_string(content)
    if quote_kind := {"'": "single", '"': "double"}.get(value[:1]):
        raise ValueError(f"unsupported or malformed {quote_kind}-quoted YAML scalar")
    value = re.split(r"(?:^|[ \t]+)#", value, maxsplit=1)[0].rstrip(" \t")
    # A compact block collection can start on the same line as its sequence
    # indicator. It is not a scalar keyword. Quoted literals were handled
    # above; a colon inside a URL or namespace is not a mapping separator.
    if sequence_item and (re.match(r"^[?-](?:[ \t]|$)", value) or re.search(r":(?:[ \t]|$)", value)):
        return None
    # Block-scalar headers describe following lines; they are not the scalar text.
    # This bounded parser only supports single-line values.
    if value.startswith(("|", ">")):
        raise ValueError("unsupported YAML block scalar; use a single-line discoverability value")
    # Aliases cannot be typed without resolving the document's anchors.
    if value.startswith("*"):
        return None
    if value.startswith(("[", "{")):
        return [] if value == "[]" else None
    # YAML plain scalars cannot contain a mapping separator. Quoted text,
    # comments, collection forms and sequence mappings were handled above.
    if re.search(r":(?:[ \t]|$)", value):
        raise ValueError("quote a discoverability value containing a YAML mapping separator")
    if tag is not None:
        return value
    if value in {"[]", ""}:
        return [] if value == "[]" else ""
    if value in {"true", "True", "TRUE", "false", "False", "FALSE"}:
        return value.lower() == "true"
    if value in {"null", "Null", "NULL", "~"}:
        return None
    # Numeric values are invalid for this gate; classify YAML 1.2 core forms
    # without creating huge integers or non-finite, non-JSON floats.
    if re.fullmatch(
        r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
        r"|0o[0-7]+|0x[0-9a-fA-F]+|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)",
        value,
    ):
        return None
    return value


def _discoverability_header(line: str) -> re.Match[str] | None:
    """Match a direct root key by its decoded YAML name."""
    plain = re.match(r"^discoverability[ \t]*:(?=[ \t]|$)", line)
    if plain or not line.startswith(("'", '"')):
        return plain
    quoted = re.match(r'''^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*')[ \t]*:(?=[ \t]|$)''', line)
    if quoted:
        try:
            key = parse_scalar(quoted.group(1))
        except ValueError:
            return None  # Other top-level declarations are outside this partial parser.
        if key == "discoverability":
            return quoted
    return None


def parse_shipwise_discoverability(path: Path, max_input_bytes: int | None = None) -> dict:
    try:
        # read_input_text normalizes CR/LF pairs and CR to LF. YAML 1.2
        # keeps NEL, line separator and paragraph separator inside the line.
        # A UTF-8 signature belongs to the stream, not to its first key.
        # Strip it only after checking the full encoded input against the limit.
        lines = read_input_text(path, max_input_bytes).removeprefix("\ufeff").split("\n")
    except OSError as exc:
        raise ValueError(f"cannot read project yaml: {exc}") from exc

    in_block = found_block = seen_key = False
    current_list: str | None = None
    data: dict[str, object] = {}

    for line_number, line in enumerate(lines, start=1):
        if not line.strip(" \t") or line.lstrip(" \t").startswith("#"):
            continue
        if not line.startswith(" "):
            # Keep reading sibling keys without consuming their values. A
            # second plain declaration is ambiguous, even with an inline value.
            in_block = False
            if re.match(r"^(?:---|\.\.\.)(?:[ \t]|$)", line):
                if found_block:
                    break
                seen_key = False
            elif header := _discoverability_header(line):
                if seen_key:
                    raise ValueError(f"{path}: duplicate top-level discoverability key at line {line_number}")
                seen_key = True
                value = line[header.end():].lstrip(" \t")
                if not value or value.startswith("#"):
                    in_block = found_block = True
            continue
        if not in_block:
            continue
        if line.startswith("    - "):
            if not current_list:
                raise ValueError(f"{path}: list item without list key in discoverability block")
            data.setdefault(current_list, [])
            if not isinstance(data[current_list], list):
                raise ValueError(f"{path}: {current_list} is not a list")
            data[current_list].append(parse_scalar(line.removeprefix("    - "), sequence_item=True))
            continue
        # Only direct two-space members belong to this restricted block.
        # Reject nested mappings rather than promoting their keys.
        indentation = len(line) - len(line.lstrip(" "))
        # In a plain block key a colon is literal unless followed by
        # separation whitespace or end of line (e.g. "description:alt: text").
        # A colon in a trailing comment cannot introduce a field.
        if indentation != 2 or line[2:].startswith("\t"):
            raise ValueError(f"{path}: unsupported discoverability line")
        member = line[2:]
        if member.startswith(("'", '"')):
            quoted = re.match(r'''("(?:[^"\\]|\\.)*"|'(?:[^']|'')*')[ \t]*:(?=[ \t]|$)''', member)
            if not quoted:
                raise ValueError(f"{path}: unsupported discoverability line")
            key = parse_scalar(quoted.group(1))
            raw_value = member[quoted.end():]
        else:
            key_region = re.split(r"[ \t]#", member, maxsplit=1)[0]
            separator = re.search(r":(?=[ \t]|$)", key_region)
            if separator is None:
                raise ValueError(f"{path}: unsupported discoverability line")
            key = member[:separator.start()].rstrip(" \t")
            raw_value = member[separator.end():]
        if key in data:
            raise ValueError(f"{path}: duplicate discoverability key at line {line_number}")
        empty_header = not raw_value.strip(" \t") or raw_value.lstrip(" \t").startswith("#")
        value = [] if empty_header else parse_scalar(raw_value)
        data[key] = value
        # An inline [] is a complete value, not the start of a block sequence.
        current_list = key if empty_header else None

    if not found_block:
        raise ValueError(f"{path}: missing discoverability block")
    return data


def check_item(ok: bool, evidence: object, reason: str = "", *, severity: str = "error") -> dict:
    result = {"status": "ok" if ok else "error", "evidence": evidence}
    if severity == "warning":
        result["severity"] = severity
    if reason and not ok:
        result["reason"] = reason
    return result


def collect_community_files(root: Path, max_input_bytes: int | None = None) -> dict:
    issue_templates = root / ".github" / "ISSUE_TEMPLATE"
    paths, discovery_errors = _community_file_inventory(root)
    unknown = {key for error in discovery_errors for key in error["checks"]}
    template_candidates = []
    template_errors = []
    try:
        for path in issue_templates.iterdir():
            if path.suffix.lower() not in {".md", ".yml"} or path.name.lower() == "config.yml":
                continue
            try:
                info = path.stat()
            except (FileNotFoundError, NotADirectoryError):
                continue  # Vanished entries and dangling links are not regular files.
            except OSError:
                template_errors.append(str(path.relative_to(root)))
                continue
            if stat.S_ISREG(info.st_mode) and info.st_size > 0:
                template_candidates.append(str(path.relative_to(root)))
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        template_errors.append(str(issue_templates.relative_to(root)))
    template_candidates.sort()
    return {
        **{key: True if value else (None if key in unknown else False) for key, value in paths.items()},
        **({"community_file_errors": discovery_errors} if discovery_errors else {}),
        "issue_templates": True if template_candidates else (None if template_errors else False),
        **({"issue_template_errors": sorted(set(template_errors))} if template_errors else {}),
        "community_file_paths": paths,
        "issue_template_candidates": template_candidates,
    }


def evaluate_shipwise_project(root: Path, project_yaml: Path, max_input_bytes: int | None = None, *, community_files: dict | None = None) -> dict:
    discoverability = parse_shipwise_discoverability(project_yaml, max_input_bytes)
    topics = discoverability.get("topics")
    keywords = discoverability.get("keywords")
    text_fields = {
        field: discoverability.get(field, "")
        for field in ("description", "primary_keyword", "homepage_url")
    }
    type_errors = {}
    for field, value in text_fields.items():
        if not isinstance(value, str):
            type_errors[field] = check_item(False, None, f"discoverability.{field} must be a string")
            text_fields[field] = ""
            if field == "homepage_url":
                discoverability[field] = None
    homepage = text_fields["homepage_url"]
    primary_keyword = text_fields["primary_keyword"].strip()
    description = text_fields["description"].strip()

    if "social_image_set" in discoverability and not isinstance(discoverability["social_image_set"], bool):
        type_errors["social_image_set"] = check_item(
            False, discoverability["social_image_set"], "discoverability.social_image_set must be a boolean"
        )

    for field, value in (("topics", topics), ("keywords", keywords)):
        if field in discoverability and not isinstance(value, list):
            type_errors[field] = check_item(False, None, f"discoverability.{field} must be a list")
    if not isinstance(topics, list):
        topics = []
    if not isinstance(keywords, list):
        keywords = []
    normalized_homepage = normalize_homepage(homepage, strict=bool(homepage), label="discoverability.homepage_url")
    homepage_has_credentials = False
    if normalized_homepage:
        parsed_homepage = urllib.parse.urlparse(normalized_homepage)
        homepage_has_credentials = parsed_homepage.username is not None or parsed_homepage.password is not None
        normalized_homepage = public_http.redact_url(normalized_homepage)
        discoverability["homepage_url"] = public_http.redact_url(str(homepage))
    if community_files is None:
        community_files = collect_community_files(root, max_input_bytes)

    invalid_topics = [
        item for item in topics
        if not isinstance(item, str) or re.fullmatch(r"[a-z0-9-]{1,50}", item) is None
    ]
    # Invalid topic values may be unhashable; retain them as error evidence.
    duplicate_topics = []
    for item in topics:
        if topics.count(item) > 1 and item not in duplicate_topics:
            duplicate_topics.append(item)
    duplicate_topics.sort(key=str)
    invalid_keyword_indexes = [
        index for index, item in enumerate(keywords)
        if not isinstance(item, str) or not item.strip()
    ]
    primary_occurrences = description.casefold().count(primary_keyword.casefold()) if primary_keyword and description else 0
    primary_in_description = bool(
        primary_occurrences
    )

    checks = {
        "description": check_item(bool(description), description, "missing discoverability.description", severity="warning"),
        "primary_keyword": check_item(bool(primary_keyword), primary_keyword, "missing discoverability.primary_keyword", severity="warning"),
        "primary_keyword_in_description": check_item(
            primary_in_description,
            {"primary_keyword": primary_keyword, "description": description},
            "review description relevance; exact primary-keyword wording is optional",
            severity="warning",
        ),
        "keywords": check_item(
            bool(keywords) and not invalid_keyword_indexes,
            keywords,
            f"discoverability.keywords has invalid nonblank-string entries at indexes {invalid_keyword_indexes}"
            if invalid_keyword_indexes else "missing discoverability.keywords",
            severity="error" if invalid_keyword_indexes else "warning",
        ),
        "topics_count": check_item(len(topics) <= 20, len(topics), "GitHub allows at most 20 topics; no minimum is required"),
        "topics_format": check_item(not invalid_topics, invalid_topics, "topics must be lowercase hyphenated GitHub topic slugs"),
        "topics_unique": check_item(not duplicate_topics, duplicate_topics, "topics must not contain duplicates"),
        "homepage_url": check_item(
            bool(normalized_homepage) and not homepage_has_credentials,
            normalized_homepage,
            "URL credentials are not allowed" if homepage_has_credentials else "missing discoverability.homepage_url",
            severity="error" if homepage_has_credentials else "warning",
        ),
        "social_image_set": check_item(
            discoverability.get("social_image_set") is True,
            discoverability.get("social_image_set"),
            "social preview image is not marked as set",
            severity="warning",
        ),
        "readme": check_item(community_files["readme"], community_files["readme"], "README missing"),
        "license": check_item(community_files["license"], community_files["license"], "LICENSE missing"),
        "contributing": check_item(
            community_files["contributing"], community_files["contributing"], "CONTRIBUTING missing", severity="warning"
        ),
        "code_of_conduct": check_item(
            community_files["code_of_conduct"], community_files["code_of_conduct"], "CODE_OF_CONDUCT missing", severity="warning"
        ),
        "security": check_item(community_files["security"], community_files["security"], "SECURITY missing", severity="warning"),
        "issue_templates": check_item(
            community_files["issue_templates"], community_files["issue_templates"], "issue templates missing", severity="warning"
        ),
        "support_path": check_item(
            community_files["issue_templates"] or community_files["contributing"] or community_files["support"],
            {**community_files, "validation_scope": "candidate file presence; GitHub support path not validated"},
            "verify a reachable support route; it may be linked in the README or hosted elsewhere",
            severity="warning",
        ),
    }

    for name in ("readme", "license", "contributing", "code_of_conduct", "security"):
        if community_files[name] is None:
            checks[name].update(status="unknown", reason="Community-file discovery was incomplete.")
    if community_files["issue_templates"] is None:
        for name in ("issue_templates", "support_path"):
            if checks[name]["status"] != "ok":
                checks[name].update(status="unknown", reason="Issue-template discovery was incomplete.")
    if checks["support_path"]["status"] != "ok" and any(
        community_files[name] is None for name in ("contributing", "support")
    ):
        checks["support_path"].update(status="unknown", reason="Support candidate discovery was incomplete.")
    checks.update(type_errors)

    return {
        "project_yaml": str(project_yaml),
        "discoverability": discoverability,
        "community_files": community_files,
        "keyword_observations": {
            "primary_keyword_occurrences": primary_occurrences,
            "matching_basis": "casefolded_substring",
            "interpretation": "Includes word fragments; repetition alone does not establish keyword stuffing.",
        },
        "checks": checks,
    }


def collect_errors(evidence: dict, *, retest_homepages: set[str] | None = None) -> list[dict]:
    errors: list[dict] = []
    for item in evidence.get("community_files", {}).get("community_file_errors", []):
        errors.append({"surface": "community", "status": "error", **item,
                       "reason_code": "community_file_discovery_error",
                       "reason": "Could not fully inspect community-file candidates."})
    for path in evidence.get("community_files", {}).get("issue_template_errors", []):
        errors.append({"surface": "community", "status": "error", "path": path,
                       "reason_code": "issue_template_discovery_error",
                       "reason": "Could not fully inspect issue-template candidates."})
    for item in evidence.get("manifests", {}).get("errors", []):
        errors.append({"surface": "manifest", **item})

    for item in evidence.get("readmes", []):
        if item.get("status") == "error":
            errors.append({"surface": "readme", **item})

    shipwise = evidence.get("shipwise", {})
    if shipwise.get("status") == "error":
        errors.append({"surface": "shipwise", "status": "error", "path": shipwise["project_yaml"], "reason_code": shipwise["reason_code"], "reason": shipwise["reason"]})

    for homepage, checks in evidence.get("site", {}).items():
        for resource, resource_check in checks.items():
            if resource_check.get("status") == "error" and resource_check.get("observation") != "not_configured":
                errors.append({
                    "surface": "site",
                    "resource": resource,
                    **({"retest_homepage": homepage} if retest_homepages and homepage in retest_homepages else {}),
                    "url": resource_check.get("url", homepage),
                    "reason": resource_check.get("reason", f"{resource} check failed"),
                })

    for name, item in evidence.get("shipwise", {}).get("checks", {}).items():
        if item.get("status") == "error" and item.get("severity") != "warning":
            errors.append({"surface": "shipwise", "check": name, "reason": item.get("reason", "check failed")})

    return errors


def repository_identity(value: object) -> str | None:
    """Compare declared source URLs, without treating a homepage or name as ownership."""
    if isinstance(value, dict):
        value = value.get("url")
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().removeprefix("git+")
    if value.startswith("github:"):
        value = "https://github.com/" + value.removeprefix("github:")
    elif re.fullmatch(r"[\w.-]+/[\w.-]+", value):
        value = "https://github.com/" + value
    elif re.fullmatch(r"[^/@\s]+@[^/:\s]+:.+", value):
        value = "ssh://" + value.replace(":", "/", 1)
    try:
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme not in {"http", "https", "git", "ssh"} or not parsed.hostname or parsed.query or parsed.fragment:
            return None
        port = parsed.port
        if port is not None and (parsed.scheme, port) not in {("http", 80), ("https", 443), ("ssh", 22), ("git", 9418)}:
            return None
        host = parsed.hostname.lower()
        path = parsed.path.rstrip("/").removesuffix(".git")
        if not path or path == "/":
            return None
        if host == "github.com":
            if re.fullmatch(r"/[\w.-]+/[\w.-]+", path) is None:
                return None
            path = path.lower()
        return host + path
    except ValueError:
        return None


def uses_public_npm_registry(value: object) -> bool:
    """The implicit registry and equivalent public HTTPS root are eligible."""
    if value is None:
        return True
    endpoint = normalize_homepage(value)
    if not endpoint:
        return False
    parsed = urllib.parse.urlsplit(endpoint)
    return (parsed.scheme == "https" and parsed.hostname == "registry.npmjs.org"
            and parsed.port in (None, 443) and parsed.username is None
            and parsed.password is None and not parsed.path and not parsed.query)


def npm_query_versions(manifests: list[dict], explicit_names: list[str]) -> dict[str, str | None]:
    """Choose one comparable version, using the same scope that admitted the name."""
    public: dict[str, list] = {name: [] for name in explicit_names}
    explicit_only: dict[str, list] = {}
    for item in manifests:
        name = item.get("name")
        if item.get("status") == "error" or not isinstance(name, str) or not name:
            continue
        config = item.get("publishConfig")
        registry = config.get("registry") if isinstance(config, dict) else None
        access = config.get("access") if isinstance(config, dict) else None
        if (item.get("private", False) is False and access in (None, "public")
                and uses_public_npm_registry(registry)):
            public.setdefault(name, []).append(item.get("version"))
        elif name in explicit_names:
            explicit_only.setdefault(name, []).append(item.get("version"))

    result = {}
    for name, versions in public.items():
        candidates = versions or explicit_only.get(name, [])
        first = candidates[0] if candidates else None
        result[name] = first if isinstance(first, str) and first.strip() and all(v == first for v in candidates) else None
    return result


def npm_registry_check(name: str, local_version: object = None, expected_repository: object = None, *, cwd: Path | None = None) -> dict:
    registry = "https://registry.npmjs.org"
    # npm chooses a per-scope registry before --registry, including the
    # configured default scope for unscoped operands.
    args = ["npm", "view", "--json", "--registry", registry, "--scope="]
    if name.startswith("@"):
        args.append(f"--{name.partition('/')[0]}:registry={registry}")
    result = run_cmd([*args, "--", name], cwd=cwd)
    result.update({"registry": "npmjs.org", "local_version": local_version,
                   "expected_repository": expected_repository, "repository_matches": None})
    if result.get("status") != "ok":
        return result
    raw_metadata = result.pop("stdout", "")
    try:
        data = json.loads(raw_metadata, parse_float=finite_json_number, parse_constant=finite_json_number)
        if (not isinstance(data, dict) or data.get("name") != name
                or not isinstance(data.get("version"), str) or not data["version"].strip()):
            raise ValueError("npm response lacks exact package identity/version")
        repository = data.get("repository")
        result.update({"name": data["name"], "published_version": data["version"], "repository": repository,
                       "package_url": "https://www.npmjs.com/package/" + name, "metadata": data})
        # Keep parsed metadata so recursive URL redaction also covers escaped JSON URLs.
        actual, expected = repository_identity(repository), repository_identity(expected_repository)
        result["repository_matches"] = actual == expected if actual and expected else None
        if isinstance(local_version, str):
            result["version_matches"] = local_version == data["version"]
    except (ValueError, RecursionError):
        result.update({"status": "error", "reason": "cannot verify exact package identity/version from npm response"})
    return result


def crate_registry_check(name: str, local_version: object = None, expected_repository: object = None) -> dict:
    local_version = local_version if isinstance(local_version, str) and local_version.strip() else None
    url = "https://crates.io/api/v1/crates/" + urllib.parse.quote(name, safe="")
    response = public_http.fetch_public_url(url)
    result = {key: value for key, value in response.items() if key != "body"}
    result.update({"registry": "crates.io", "local_version": local_version,
                   "expected_repository": expected_repository, "repository_matches": None})
    if response.get("http_status") == 404:
        result["observation"] = "missing"
    if response.get("status") != "ok":
        return result
    try:
        if response.get("body_truncated"):
            raise ValueError("truncated crates.io response")
        data = json.loads(response.get("body", ""), parse_float=finite_json_number, parse_constant=finite_json_number)
        crate = data.get("crate") if isinstance(data, dict) else None
        if (not isinstance(crate, dict) or crate.get("id") != name
                or not isinstance(crate.get("max_version"), str) or not crate["max_version"].strip()):
            raise ValueError("crates.io response lacks exact crate identity/version")
        repository = crate.get("repository")
        result.update({"name": crate["id"], "published_version": crate["max_version"],
                       "package_url": "https://crates.io/crates/" + name, "repository": repository})
        actual, expected = repository_identity(repository), repository_identity(expected_repository)
        result["repository_matches"] = actual == expected if actual and expected else None
        if isinstance(local_version, str):
            result["version_matches"] = local_version == crate["max_version"]
    except (ValueError, RecursionError):
        result.update({"status": "error", "reason": "cannot verify exact crate identity/version from crates.io response"})
    return result


def _enrich_repo_evidence(evidence: dict) -> dict:
    """Attach Report Envelope fields; works from checkout without install."""
    try:
        from seo_agent_suite.report import enrich_repo_evidence
    except ImportError:
        src = Path(__file__).resolve().parents[1] / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        from seo_agent_suite.report import enrich_repo_evidence
    return enrich_repo_evidence(evidence)


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect repo/package SEO baseline evidence.")
    parser.add_argument("--root", default=".", help="Repository root to inspect.")
    parser.add_argument("--homepage", action="append", default=[], help="Homepage URL to check. Can be repeated.")
    parser.add_argument("--npm", action="append", default=[], help="npm package name to verify. Can be repeated.")
    parser.add_argument("--crate", action="append", default=[], help="crates.io package name to verify. Can be repeated.")
    parser.add_argument("--project-yaml", help="Shipwise project.yaml to validate against discoverability checks.")
    parser.add_argument(
        "--max-input-bytes", type=nonnegative_input_bytes,
        help="Optional per-file byte limit for direct JSON/TOML/README/Shipwise YAML reads; 0 rejects nonempty files. Not a total, subprocess, or network limit.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON Report Envelope.")
    args = parser.parse_args()
    if args.root == "":
        parser.error("--root must be a nonempty path")
    if args.project_yaml == "":
        parser.error("--project-yaml must be a nonempty path")

    if any(not homepage.strip() for homepage in args.homepage):
        parser.error("--homepage must be a nonempty http(s) URL")

    root = Path(args.root).resolve()
    if not root.is_dir():
        parser.error(f"--root must be an existing directory: {root}")
    manifests = collect_manifests(root, args.max_input_bytes)
    try:
        explicit_homepages = [
            url for url in (normalize_homepage(item, strict=True, label="--homepage") for item in args.homepage) if url
        ]
    except ValueError as exc:
        parser.error(str(exc))
    repo_view = run_cmd(["gh", "repo", "view", "--json", "nameWithOwner,url,description,homepageUrl,repositoryTopics,visibility,defaultBranchRef"], cwd=root)
    remote = run_cmd(["git", "remote", "get-url", "origin"], cwd=root)
    expected_repository = (remote.get("stdout") or None) if remote.get("status") == "ok" else None
    github_homepages = []
    if repo_view.get("status") == "ok":
        try:
            github = json.loads(repo_view.get("stdout", ""))
            # A slug is not host-qualified (GitHub Enterprise can use the
            # same owner/name as github.com). Retain origin if gh lacks a URL.
            repo_url = github.get("url") if isinstance(github, dict) else None
            if normalize_homepage(repo_url):
                expected_repository = repo_url
            homepage = normalize_homepage(github.get("homepageUrl"), strict=True, label="GitHub homepage") if isinstance(github, dict) else None
            if homepage:
                github_homepages.append(homepage)
        except (ValueError, TypeError):
            if repo_view.get("stdout"):
                repo_view.update({"status": "error", "reason": "cannot collect GitHub homepage from repo metadata"})
    homepages = list(dict.fromkeys(explicit_homepages + infer_homepages(manifests) + github_homepages))
    npm_packages: list[str] = []
    crate_names: list[str] = []
    for option, values, registry, names in (
        ("--npm", args.npm, "npm", npm_packages),
        ("--crate", args.crate, "cargo", crate_names),
    ):
        for name in values:
            name_error = registry_name_error(name, registry, option)
            if name_error:
                manifests["errors"].append(name_error)
            elif name not in names:
                names.append(name)

    npm_versions = npm_query_versions(manifests["npm"], npm_packages)
    cargo_packages = [item for item in [manifests.get("cargo"), *manifests.get("cargo_members", [])] if isinstance(item, dict)]
    for cargo in cargo_packages:
        publish = cargo.get("publish")
        public_target = publish is None or publish is True or (isinstance(publish, list) and "crates-io" in publish)
        if cargo.get("status") != "error" and cargo.get("name") and public_target and cargo["name"] not in crate_names:
            crate_names.append(cargo["name"])

    community_files = collect_community_files(root, args.max_input_bytes)
    shipwise = {}
    if args.project_yaml:
        project_yaml = Path(args.project_yaml).resolve()
        try:
            shipwise = evaluate_shipwise_project(root, project_yaml, args.max_input_bytes, community_files=community_files)
        except InputTooLargeError as exc:
            shipwise = {"project_yaml": str(project_yaml), "status": "error", "reason_code": "input_too_large", "reason": str(exc)}
        except ValueError as exc:
            parser.error(str(exc))

    site = {}
    redacted_homepages = set()
    for homepage in homepages:
        safe_homepage = public_http.redact_url(homepage)
        if safe_homepage != homepage:
            # Even an exact sibling can share this report key. Never replay a
            # redacted input as though the sanitized URL were the original.
            redacted_homepages.add(safe_homepage)
        checks = site_resource_checks(homepage)
        # Redacted URLs can coincide; a passing duplicate must not hide a failure.
        if safe_homepage not in site or checks["homepage"]["status"] == "error":
            site[safe_homepage] = checks

    evidence = {
        "root": str(root),
        "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "git": {
            "status": run_cmd(["git", "status", "--short", "--branch"], cwd=root),
            "remote": remote,
            "head": run_cmd(["git", "rev-parse", "HEAD"], cwd=root),
            "repo_view": repo_view,
        },
        "manifests": manifests,
        "readmes": collect_readmes(root, args.max_input_bytes,
                                    candidates=community_files.get("community_file_paths", {}).get("readme")),
        "registry": {
            "npm": {pkg: npm_registry_check(pkg, version, expected_repository, cwd=root) for pkg, version in npm_versions.items()},
            "crates": {crate: crate_registry_check(crate, next((item.get("version") for item in cargo_packages if item.get("name") == crate), None), expected_repository) for crate in crate_names},
        },
        "site": site,
        "community_files": community_files,
        "shipwise": shipwise,
    }
    if args.max_input_bytes is not None:
        evidence["max_input_bytes"] = args.max_input_bytes
    evidence = redact_evidence(evidence)
    errors = collect_errors(evidence, retest_homepages=site.keys() - redacted_homepages)
    evidence["status"] = "error" if errors else "ok"
    evidence["errors"] = errors
    evidence = _enrich_repo_evidence(evidence)

    if args.json:
        print(json.dumps(evidence, indent=2, sort_keys=True))
    else:
        print(f"root: {root}")
        print(f"npm packages: {', '.join(npm_versions) or 'none'}")
        print(f"crates: {', '.join(crate_names) or 'none'}")
        print(f"homepages: {', '.join(site) or 'none'}")
        sys.stdout.write(f"status: {evidence['status']}\n")
        sys.stdout.write(f"findings: {len(evidence.get('findings') or [])}\n")
        if errors:
            sys.stdout.write("errors:\n")
            for item in errors:
                sys.stdout.write(f"- {item.get('surface')}: {item.get('reason')}\n")
        print("Run with --json for full evidence + findings.")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
