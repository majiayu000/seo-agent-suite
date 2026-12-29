"""seo-agent console entrypoint."""

from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import Sequence

from seo_agent_suite import SCHEMA_VERSION, __version__
from seo_agent_suite.comparison_metadata import build_site_comparison_metadata
from seo_agent_suite.comparison_runtime import resolve_site_runtime_policy
from seo_agent_suite.paths import load_script, scripts_dir, suite_root
from seo_agent_suite.report import (
    attach_envelope,
    findings_from_repo_baseline,
    enrich_site_result,
)


def _nonnegative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a nonnegative integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    return number


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def cmd_version(_: argparse.Namespace) -> int:
    root = suite_root()
    print(f"seo-agent-suite {__version__}")
    print(f"schema_version {SCHEMA_VERSION}")
    print(f"suite_root {root}")
    return 0


def cmd_doctor(_: argparse.Namespace) -> int:
    """Environment self-check for agents (core paths need no network)."""
    import shutil

    root = suite_root()
    try:
        scripts = scripts_dir()
    except FileNotFoundError:
        # A missing collector directory is a diagnostic result in its own right.
        scripts = None
    checks = {
        "suite_root": str(root),
        "scripts_dir": str(scripts) if scripts is not None else None,
        "python": sys.executable,
        "version": __version__,
        "schema_version": SCHEMA_VERSION,
        "has_repo_script": scripts is not None and (scripts / "repo_seo_baseline.py").is_file(),
        "has_site_script": scripts is not None and (scripts / "site_meta_audit.py").is_file(),
        "has_public_http": scripts is not None and (scripts / "public_http.py").is_file(),
        "tools": {
            "gh": bool(shutil.which("gh")),
            "npm": bool(shutil.which("npm")),
            "cargo": bool(shutil.which("cargo")),
            "git": bool(shutil.which("git")),
        },
        "mcp_extra": False,
    }
    try:
        from seo_agent_suite.mcp_server import _require_mcp

        _require_mcp()  # Check the server class without constructing or running it.
        checks["mcp_extra"] = True
    except ImportError:
        pass

    ok = checks["has_repo_script"] and checks["has_site_script"] and checks["has_public_http"]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "tool_version": __version__,
        "status": "ok" if ok else "error",
        "doctor": checks,
    }
    _print_json(payload)
    return 0 if ok else 1


def cmd_repo_baseline(args: argparse.Namespace) -> int:
    module = load_script("repo_seo_baseline.py")
    # Bind parsed paths and package selectors: their values may start with "-".
    argv = ["repo_seo_baseline.py", f"--root={args.root}", "--json"]
    for homepage in args.homepage or []:
        argv.extend(["--homepage", homepage])
    for npm in args.npm or []:
        argv.append(f"--npm={npm}")
    for crate in args.crate or []:
        argv.append(f"--crate={crate}")
    if args.project_yaml is not None:
        argv.append(f"--project-yaml={args.project_yaml}")

    if getattr(args, "max_input_bytes", None) is not None:
        argv.extend(["--max-input-bytes", str(args.max_input_bytes)])

    buf = io.StringIO()
    old_argv = sys.argv
    try:
        sys.argv = argv
        with redirect_stdout(buf):
            code = module.main()
    except SystemExit as exc:
        code = int(exc.code or 2)
    finally:
        sys.argv = old_argv

    text = buf.getvalue().strip()
    if not text:
        return code if code is not None else 2
    try:
        evidence = json.loads(text)
    except json.JSONDecodeError:
        sys.stdout.write(buf.getvalue())
        return code

    if "findings" not in evidence or "schema_version" not in evidence:
        evidence = attach_envelope(
            evidence,
            target_kind="repo",
            target_id=str(evidence.get("root") or Path(args.root).resolve()),
            findings=findings_from_repo_baseline(evidence),
            status=evidence.get("status"),
        )

    if args.json:
        _print_json(evidence)
    else:
        print(f"root: {evidence.get('root')}")
        print(f"status: {evidence.get('status')}")
        print(f"findings: {len(evidence.get('findings') or [])}")
        errors = evidence.get("errors") or []
        if errors:
            print("errors:")
            for item in errors:
                print(f"- {item.get('surface')}: {item.get('reason')}")
        print("Run with --json for full evidence + findings.")
    return 1 if evidence.get("errors") else 0


def cmd_site_meta(args: argparse.Namespace) -> int:
    module = load_script("site_meta_audit.py")
    audit_options = {
        name: value for name in ("max_http_attempts", "max_http_body_bytes")
        if (value := getattr(args, name, None)) is not None
    }
    result = module.audit(args.url, **audit_options)
    if "findings" not in result or "schema_version" not in result:
        result = enrich_site_result(result, retest_target_exact=args.url == result.get("url"))
    result["comparison"] = build_site_comparison_metadata(
        result, args.url, resolve_site_runtime_policy(module, audit_options=audit_options)
    )
    if args.json:
        _print_json(result)
    else:
        page = result.get("page", {})
        print(f"url: {result.get('url', args.url)}")
        print(f"status: {result.get('status')}")
        print(f"http_status: {page.get('http_status')}")
        if page.get("status") in {"error", "unavailable"} and page.get("reason"):
            print(f"reason: {page.get('reason')}")
        print(f"title: {result.get('title')}")
        print(f"findings: {len(result.get('findings') or [])}")
    page = result.get("page", {})
    return 0 if page.get("status") == "ok" else 1


class _ComparisonOutputError(Exception):
    """A comparison was computed, but its result could not be delivered."""


def cmd_compare(args: argparse.Namespace) -> int:
    """Read exactly two regular files; never invoke a collector or provider."""
    import hashlib
    import os
    import stat

    from seo_agent_suite.compare import (
        EXIT_CODES, MAX_INPUT_BYTES, compare_reports, invalid_input_result,
    )

    inputs = []
    result = None
    for side in ("before", "after"):
        fd = None
        try:
            path = getattr(args, side)
            if path == "-":
                result = invalid_input_result(side, "stdin_not_supported")
                break
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                result = invalid_input_result(side, "expected_regular_file")
                break
            with os.fdopen(fd, "rb") as stream:
                fd = None
                data = stream.read(MAX_INPUT_BYTES + 1)
            inputs.append(data)
        except (OSError, ValueError):
            result = invalid_input_result(side, "unreadable_file")
            break
        finally:
            if fd is not None:
                os.close(fd)
    if result is None:
        result = compare_reports(*inputs)
    else:
        # A later read failure does not invalidate bytes already collected.
        for side, data in zip(("before", "after"), inputs):
            if len(data) <= MAX_INPUT_BYTES:
                result["inputs"][side]["sha256"] = hashlib.sha256(data).hexdigest()
    if sys.stdout is None or getattr(sys.stdout, "closed", False):
        raise _ComparisonOutputError
    # Buffered destinations may report their first error only on flush.
    try:
        if args.json:
            _print_json(result)
        else:
            print(f"comparison: {result['status']}")
            print("Scope: five recorded raw-HTML presence checks; resources excluded.")
            if result["counts"] is not None:
                for key, count in result["counts"].items():
                    print(f"{key}: {count}")
                print("Resolved means passed in this capture, not deployed or indexed.")
            else:
                for reason in result["reasons"]:
                    print(f"{reason['input']}: {reason['code']}")
        sys.stdout.flush()
    except OSError as exc:
        raise _ComparisonOutputError from exc
    return EXIT_CODES[result["status"]]


def cmd_mcp(_: argparse.Namespace) -> int:
    try:
        from seo_agent_suite.mcp_server import build_server

        server = build_server()
    except ImportError as exc:
        print(
            "MCP extra not installed. Install with: pip install 'seo-agent-suite[mcp]'",
            file=sys.stderr,
        )
        print(f"detail: {exc}", file=sys.stderr)
        return 2
    server.run(transport="stdio")
    return 0


class _VersionExit(SystemExit):
    """Successful early exit for the global --version action."""


class _VersionAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        raise _VersionExit(cmd_version(namespace))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seo-agent",
        description=(
            "Evidence-backed SEO audits for agents. "
            "Works with Codex skills, Cursor, Claude Code, or MCP."
        ),
    )
    parser.add_argument("--version", action=_VersionAction, nargs=0, help="Print version and exit.")
    sub = parser.add_subparsers(dest="command")

    p_ver = sub.add_parser("version", help="Show package / schema version and suite root.")
    p_ver.set_defaults(func=cmd_version)

    p_doc = sub.add_parser("doctor", help="Check that scripts and local tools are available.")
    p_doc.set_defaults(func=cmd_doctor)

    p_repo = sub.add_parser(
        "repo-baseline",
        aliases=["repo"],
        help="Collect repository / package / optional Shipwise discoverability evidence.",
    )
    p_repo.add_argument("--root", default=".", help="Repository root to inspect.")
    p_repo.add_argument("--homepage", action="append", default=[], help="Homepage URL. Repeatable.")
    p_repo.add_argument("--npm", action="append", default=[], help="npm package name. Repeatable.")
    p_repo.add_argument("--crate", action="append", default=[], help="crates.io package name. Repeatable.")
    p_repo.add_argument(
        "--project-yaml",
        help="Optional Shipwise project.yaml (adapter; suite works without Shipwise).",
    )
    p_repo.add_argument(
        "--max-input-bytes", type=_nonnegative_int,
        help="Optional per-file byte limit for direct JSON/TOML/README/Shipwise YAML reads; 0 rejects nonempty files. Not a total, subprocess, or network limit.",
    )
    p_repo.add_argument("--json", action="store_true", help="Emit JSON Report Envelope.")
    p_repo.set_defaults(func=cmd_repo_baseline)

    p_site = sub.add_parser(
        "site-meta",
        aliases=["site"],
        help="Audit crawlable metadata for one public URL.",
    )
    p_site.add_argument("url", help="Public http(s) URL to inspect.")
    p_site.add_argument(
        "--max-http-attempts", type=_nonnegative_int,
        help="Optional logical target-attempt allowance shared across this audit; 0 starts no HTTP attempts.",
    )
    p_site.add_argument(
        "--max-http-body-bytes", type=_nonnegative_int,
        help="Optional cumulative encoded payload bytes exposed by HTTP reads, including lookahead/partial reads; not network traffic or bytes hidden by failed reads. 0 starts no fetches.",
    )
    p_site.add_argument("--json", action="store_true", help="Emit JSON Report Envelope.")
    p_site.set_defaults(func=cmd_site_meta)

    p_compare = sub.add_parser("compare", help="Compare two recorded reports offline.")
    p_compare.add_argument("before", help="Before report: regular UTF-8 JSON file, max 8 MiB.")
    p_compare.add_argument("after", help="After report: regular UTF-8 JSON file, max 8 MiB.")
    p_compare.add_argument("--json", action="store_true", help="Emit JSON comparison result.")
    p_compare.set_defaults(func=cmd_compare)

    p_mcp = sub.add_parser(
        "mcp",
        help="Run the optional MCP server (requires: pip install 'seo-agent-suite[mcp]').",
    )
    p_mcp.set_defaults(func=cmd_mcp)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except _VersionExit as exc:
        return int(exc.code)
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except _ComparisonOutputError:
        # The console exit must not retry the failed buffered write at shutdown
        # and replace exit 3 with 120. Embedded main([...]) keeps its stream.
        if argv is None and sys.stdout is sys.__stdout__:
            sys.stdout = None
        if sys.stderr is not None:
            try:
                print("seo-agent compare: could not write result to stdout", file=sys.stderr, flush=True)
            except (OSError, ValueError):
                # stdout and stderr may share the same closed pipe. A failed
                # best-effort diagnostic must not change the comparison exit.
                if argv is None and sys.stderr is sys.__stderr__:
                    sys.stderr = None
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
