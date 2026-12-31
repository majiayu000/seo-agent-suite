"""Stable Report Envelope + Finding helpers for agent consumption."""

from __future__ import annotations

import shlex
from typing import Any, Iterable, Mapping, MutableMapping

from seo_agent_suite import SCHEMA_VERSION, __version__

Severity = str  # high|medium|low|info
Confidence = str  # confirmed|likely|hypothesis
FindingStatus = str  # fail|pass|skip|unknown|error

_COMMUNITY_SKIP_KEYS = frozenset({"community_file_paths", "community_file_errors", "issue_template_candidates"})


def make_finding(
    *,
    id: str,
    title: str,
    severity: Severity = "medium",
    confidence: Confidence = "confirmed",
    surface: str,
    status: FindingStatus = "fail",
    detail: str = "",
    evidence: list[dict[str, Any]] | None = None,
    action: dict[str, Any] | None = None,
) -> dict[str, Any]:
    finding: dict[str, Any] = {
        "id": id,
        "title": title,
        "severity": severity,
        "confidence": confidence,
        "surface": surface,
        "status": status,
        "detail": detail,
        "evidence": evidence or [],
    }
    if action:
        finding["action"] = action
    return finding


def attach_envelope(
    payload: MutableMapping[str, Any],
    *,
    target_kind: str,
    target_id: str,
    findings: Iterable[Mapping[str, Any]],
    status: str | None = None,
) -> dict[str, Any]:
    """Add schema_version / tool_version / target / findings without dropping fields."""
    out = dict(payload)
    out["schema_version"] = SCHEMA_VERSION
    out["tool_version"] = __version__
    out["target"] = {"kind": target_kind, "id": target_id}
    out["findings"] = list(findings)
    if status is not None:
        out["status"] = status
    elif "status" not in out:
        out["status"] = _infer_status(out, out["findings"])
    return out


def _infer_status(payload: Mapping[str, Any], findings: list[Mapping[str, Any]]) -> str:
    page = payload.get("page")
    if isinstance(page, Mapping) and page.get("status") == "error":
        return "error"
    if payload.get("errors"):
        return "error"
    if any(f.get("status") in {"fail", "error"} for f in findings):
        return "partial"
    return "ok"


def _site_retest_action(summary: str, url: str | None, result: Mapping[str, Any]) -> dict[str, str]:
    if url is None:
        return {"summary": summary + " Correct the URL in the original command and keep its HTTP allowances."}
    args = ["seo-agent", "site-meta"]
    if not url.startswith("-"):
        args.append(url)
    if "execution" in result:
        execution = result["execution"]
        limits = execution.get("limits") if isinstance(execution, Mapping) else None
        flags = {"max_http_attempts": "--max-http-attempts", "max_http_body_bytes": "--max-http-body-bytes"}
        # An execution record signals an opt-in run. Never silently drop an
        # unrecognized allowance or substitute actual usage for the limit.
        if (not isinstance(limits, Mapping) or not limits
                or any(k not in flags or type(v) is not int or v < 0 for k, v in limits.items())):
            return {"summary": summary + " Use the original command with its HTTP allowances."}
        for key, flag in flags.items():
            if key in limits:
                args.extend([flag, str(limits[key])])
    args.append("--json")
    if url.startswith("-"):
        args.extend(["--", url])
    return {"summary": summary, "retest": shlex.join(args)}


def findings_from_site_audit(result: Mapping[str, Any], *, retest_target_exact: bool = True) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    page = result.get("page") if isinstance(result.get("page"), Mapping) else {}
    url = str(result.get("url") or "")
    retest_url = url if retest_target_exact else None

    if page.get("status") == "error":
        findings.append(
            make_finding(
                id="site.fetch.failed",
                title="Public page fetch failed",
                severity="high",
                confidence="confirmed",
                surface="crawl",
                status="error",
                detail=str(page.get("reason") or "fetch failed"),
                evidence=[{"kind": "url", "value": url}],
                action=_site_retest_action(
                    "Confirm the URL is public http(s) and reachable from this environment.", retest_url, result
                ),
            )
        )
        return findings

    # An unavailable page produced no check observations. The collector already
    # supplies a page_fetch_error assessment for the report envelope.
    if page.get("status") == "unavailable":
        return findings

    if result.get("capture", {}).get("scope") == "raw_response":
        return findings
    checks = result.get("checks") if isinstance(result.get("checks"), Mapping) else {}
    check_specs = (
        ("has_title", "site.meta.title", "title element", "high", "meta"),
        ("has_meta_description", "site.meta.description", "meta description", "medium", "meta"),
        ("has_canonical", "site.meta.canonical", "canonical link", "medium", "meta"),
        ("has_og_title", "site.meta.og_title", "og:title", "low", "meta"),
        ("has_json_ld", "site.meta.json_ld", "JSON-LD", "low", "meta"),
        ("has_robots_txt", "site.crawl.robots_txt", "robots.txt", "medium", "crawl"),
        ("has_sitemap_xml", "site.crawl.sitemap", "sitemap.xml", "medium", "crawl"),
    )
    for key, fid, label, severity, surface in check_specs:
        value = checks.get(key)
        resource_key = {"has_robots_txt": "robots_txt", "has_sitemap_xml": "sitemap_xml"}.get(key)
        if type(value) is not bool:
            path = f"/checks/{key}" if key in checks else "/checks"
            pointers = [path] if "checks" in result else []
            if resource_key and resource_key in checks:
                pointers.append(f"/checks/{resource_key}")
            if key == "has_sitemap_xml" and "sitemap_discovery" in checks:
                pointers.append("/checks/sitemap_discovery")
            findings.append(make_finding(
                id=f"{fid}.unknown", title=f"Cannot determine {label} presence",
                severity="info", confidence="hypothesis", surface=surface,
                status="unknown", detail=f"checks.{key} did not record a definite true or false observation.",
                evidence=[{"kind": "json_pointer", "path": p} for p in pointers],
            ))
            continue
        present = bool(value)
        truncated = result.get("capture", {}).get("body_truncated")
        if not present and surface == "meta" and (truncated or page.get("http_status") == 206):
            findings.append(make_finding(
                id=f"{fid}.unknown", title=f"Cannot determine {label} presence",
                severity="info", confidence="hypothesis", surface=surface,
                status="unknown", detail=("Truncated HTML does not establish absence." if truncated
                                          else "HTTP 206 partial HTML does not establish absence."),
                evidence=[
                    {"kind": "json_pointer", "path": f"/checks/{key}"},
                    {"kind": "json_pointer", "path": "/capture/body_truncated"},
                    {"kind": "json_pointer", "path": "/page/http_status"},
                    {"kind": "url", "value": url},
                ],
            ))
            continue
        resources = checks.get(resource_key) if resource_key else None
        discovery = checks.get("sitemap_discovery")
        if (key == "has_sitemap_xml" and not present and isinstance(discovery, Mapping)
                and discovery.get("complete") is False):
            findings.append(make_finding(
                id=f"{fid}.unknown", title=f"Cannot determine {label} availability",
                severity="info", confidence="hypothesis", surface=surface,
                status="unknown", detail="Sitemap discovery was incomplete; checked candidates cannot establish absence.",
                evidence=[{"kind": "json_pointer", "path": "/checks/sitemap_discovery"},
                          {"kind": "json_pointer", "path": "/checks/sitemap_xml"}],
            ))
            continue
        if not present and isinstance(resources, list) and resources:
            confirmed_missing = all(
                item.get("http_status") in {404, 410} for item in resources
            )
            if not confirmed_missing:
                findings.append(make_finding(
                    id=f"{fid}.unknown", title=f"Cannot determine {label} availability",
                    severity="info", confidence="hypothesis", surface=surface,
                    status="unknown", detail="Resource responses do not establish absence.",
                    evidence=[{"kind": "json_pointer", "path": f"/checks/{resource_key}"}],
                ))
                continue
        findings.append(
            make_finding(
                id=f"{fid}.{'present' if present else 'missing'}",
                title=f"{'Found' if present else 'Missing'} {label}",
                severity="info" if present else severity,
                confidence="confirmed",
                surface=surface,
                status="pass" if present else "fail",
                detail=f"checks.{key}={present}",
                evidence=[
                    {"kind": "json_pointer", "path": f"/checks/{key}"},
                    {"kind": "url", "value": url},
                ],
                action=None if present else _site_retest_action(f"Add or expose {label} for this URL.", retest_url, result),
            )
        )
    return findings


def _repo_error_action(root: str, evidence: Mapping[str, Any], error: Mapping[str, Any]) -> dict[str, str]:
    option = error.get("path")
    if error.get("surface") == "manifest" and option in ("--npm", "--crate"):
        # Rejected option values are not recorded. Omitting the selector would
        # recheck different inputs and can report success without any repair.
        return {"summary": f"Correct the package name passed to {option} and re-run the original command with its other options."}
    args = ["seo-agent", "repo-baseline", "--root", root]
    limit = evidence.get("max_input_bytes")
    if type(limit) is int and limit >= 0:
        args.extend(["--max-input-bytes", str(limit)])
    elif "max_input_bytes" in evidence or error.get("reason_code") == "input_too_large":
        # Older size errors do not record the allowance as structured data.
        return {"summary": "Re-run the original repo baseline with the same --max-input-bytes and other options."}
    if error.get("surface") == "site":
        homepage = error.get("retest_homepage")
        if not isinstance(homepage, str) or not homepage:
            return {"summary": "Re-run the original repo baseline with its original homepage selection (--homepage or repository metadata) and limits."}
        # The failed resource URL may be a sitemap, robots.txt, or a redirect;
        # repo-baseline needs the homepage that selected that resource.
        args.extend(["--homepage", homepage])
    if error.get("surface") == "shipwise":
        shipwise = evidence.get("shipwise")
        record = shipwise.get("project_yaml") if isinstance(shipwise, Mapping) else None
        if not isinstance(record, str) or not record:
            return {"summary": "Re-run the original repo baseline with the same --project-yaml and any --max-input-bytes limit."}
        args.extend(["--project-yaml", record])
    return {
        "summary": "Resolve the listed surface error, then re-run the repo baseline.",
        "retest": shlex.join([*args, "--json"]),
    }


def findings_from_repo_baseline(evidence: Mapping[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    root = str(evidence.get("root") or "")

    for err in evidence.get("errors") or []:
        if not isinstance(err, Mapping):
            continue
        surface = str(err.get("surface") or "repo")
        check = err.get("check") or err.get("path") or err.get("resource") or "error"
        findings.append(
            make_finding(
                id=f"repo.{surface}.{check}",
                title=f"{surface} issue: {check}",
                severity="high" if surface in {"shipwise", "site"} else "medium",
                confidence="confirmed",
                surface=surface,
                status="fail",
                detail=str(err.get("reason") or "check failed"),
                evidence=[{"kind": "error", "value": dict(err)}],
                action=_repo_error_action(root, evidence, err),
            )
        )

    readmes = evidence.get("readmes") or []
    community = evidence.get("community_files")
    readme_unknown = isinstance(community, Mapping) and "readme" in community and community["readme"] is None
    if isinstance(readmes, list) and not readmes and not readme_unknown:
        findings.append(
            make_finding(
                id="repo.readme.missing",
                title="No README found at repository root candidates",
                severity="high",
                confidence="confirmed",
                surface="repo",
                status="fail",
                detail="collect_readmes returned an empty list",
                evidence=[{"kind": "json_pointer", "path": "/readmes"}],
            )
        )

    if isinstance(community, Mapping):
        for name, value in community.items():
            if name in _COMMUNITY_SKIP_KEYS:
                continue
            if value is False:
                findings.append(
                    make_finding(
                        id=f"repo.community.{name}.missing",
                        title=f"Community file missing: {name}",
                        severity="low",
                        confidence="confirmed",
                        surface="repo",
                        status="fail" if name in {"readme", "license"} else "unknown",
                        detail=(f"community_files.{name}=false; review whether this file is relevant. "
                                "File presence alone does not verify quickstart, legal terms, proof or reachable support."),
                        evidence=[{"kind": "json_pointer", "path": f"/community_files/{name}"}],
                    )
                )

    for name, check in evidence.get("shipwise", {}).get("checks", {}).items():
        if check.get("severity") != "warning" or (check.get("status") == "ok" and name != "support_path"):
            continue
        findings.append(make_finding(
            id=f"repo.shipwise.{name}", title=f"Review optional discoverability evidence: {name}",
            severity="medium" if name == "support_path" else "low", confidence="confirmed",
            surface="shipwise", status="unknown",
            detail=("Support candidates require a current reachability/usability check; README links or external support may suffice."
                    if name == "support_path" else str(check.get("reason") or "Optional improvement, not a launch blocker.")),
            evidence=[{"kind": "json_pointer", "path": f"/shipwise/checks/{name}"}],
        ))

    manifests = evidence.get("manifests")
    cargo = manifests.get("cargo") if isinstance(manifests, Mapping) else None
    inherited = cargo.get("workspace_inherited_fields") if isinstance(cargo, Mapping) else None
    if isinstance(inherited, list) and inherited:
        findings.append(make_finding(
            id="repo.cargo.workspace_inheritance.unknown",
            title="Cargo workspace fields remain unresolved",
            severity="medium",
            confidence="confirmed",
            surface="manifest",
            status="unknown",
            detail=("The selected Cargo.toml declares inherited workspace fields; the audit did not resolve "
                    "an enclosing workspace. An inherited homepage is not a literal URL, and inherited "
                    "publish eligibility or version cannot establish public registry evidence."),
            evidence=[{"kind": "json_pointer", "path": "/manifests/cargo/workspace_inherited_fields"}],
            action={"summary": "If auditing the whole workspace is intended, select its root and re-run the audit."},
        ))

    for registry, packages in (evidence.get("registry") or {}).items():
        for name, package in packages.items():
            matches = package.get("repository_matches")
            verified = package.get("status") == "ok" and matches is True
            findings.append(make_finding(
                id=f"repo.registry.{registry}.{name}",
                title="Registry source metadata matches" if verified else "Registry relationship remains unverified",
                severity="info" if verified else "medium", confidence="confirmed",
                surface="registry", status="pass" if verified else "unknown",
                detail=("Exact package name and declared source repository match; this does not verify artifact contents or installation."
                        if verified else "Do not treat a same-name package, missing response or different/unavailable repository link as this project's publication. "
                        "Source-only/private distribution may be not applicable; no publication is required by this audit."),
                evidence=[{"kind": "json_pointer", "path": "/registry/" + registry + "/" + name.replace("~", "~0").replace("/", "~1")}],
            ))

    if not findings and evidence.get("status") == "ok":
        findings.append(
            make_finding(
                id="repo.baseline.ok",
                title="Repo baseline collected without structured errors",
                severity="info",
                confidence="confirmed",
                surface="repo",
                status="pass",
                detail="status=ok and errors=[] — not a ranking claim",
                evidence=[{"kind": "json_pointer", "path": "/status"}],
            )
        )
    return findings


def _is_enriched_site_result(result: Mapping[str, Any]) -> bool:
    target = result.get("target")
    findings = result.get("findings")
    finding_fields = {"id", "severity", "confidence", "surface", "status", "detail", "evidence"}
    if not (result.get("schema_version") == SCHEMA_VERSION and isinstance(target, Mapping)
            and target.get("kind") == "site" and isinstance(target.get("id"), str)
            and target["id"] == str(result.get("url") or "")
            and isinstance(result.get("tool_version"), str) and result["tool_version"]
            and result.get("status") in ("ok", "partial", "error") and isinstance(findings, list)
            and all(isinstance(row, Mapping) and finding_fields <= row.keys()
                    and isinstance(row["id"], str) and row["id"] for row in findings)):
        return False

    page = result.get("page")
    page_status = page.get("status") if isinstance(page, Mapping) else None
    if page_status != "ok" and result["status"] != "error":
        return False
    if page_status == "error":
        # This finding is mandatory for an observed fetch failure. Partial
        # envelope headers must not mask the failure with an empty inventory.
        return any(row["id"] == "site.fetch.failed" and row["status"] == "error" for row in findings)
    capture = result.get("capture")
    # An empty normalized inventory is genuine for raw responses or an
    # unavailable page, but raw HTML still needs its metadata checks.
    return bool(findings) or page_status == "unavailable" or (
        isinstance(capture, Mapping) and capture.get("scope") == "raw_response"
    )


def enrich_site_result(result: MutableMapping[str, Any], *, retest_target_exact: bool = True) -> dict[str, Any]:
    """Enrich a raw capture or preserve an already enriched site's evidence."""
    if _is_enriched_site_result(result):
        # Stored severities and evidence pointers are already in envelope format.
        # Reinterpreting them as raw collector diagnostics loses their meaning.
        out = dict(result)
        if not retest_target_exact:
            findings = []
            for row in result["findings"]:
                action = row.get("action") if isinstance(row, Mapping) else None
                if isinstance(action, Mapping) and "retest" in action:
                    row = {**row, "action": _site_retest_action(str(action.get("summary") or ""), None, result)}
                findings.append(row)
            out["findings"] = findings
        return out

    findings = findings_from_site_audit(result, retest_target_exact=retest_target_exact)
    for item in result.get("findings") or []:
        if isinstance(item, Mapping) and "code" in item:
            evidence_path = item.get("evidence")
            evidence = []
            if isinstance(evidence_path, str) and evidence_path:
                pointer = "/" + "/".join(
                    token.replace("~", "~0").replace("/", "~1")
                    for token in evidence_path.split(".")
                )
                evidence.append({"kind": "json_pointer", "path": pointer})
            findings.append({**item, **make_finding(
                id=f"site.assessment.{item['code']}", title=str(item.get("message") or item["code"]),
                severity={"error": "high", "warning": "medium"}.get(item.get("severity"), "info"),
                confidence=str(item.get("confidence") or "Hypothesis").lower(),
                surface="site", status="fail" if item.get("severity") == "error" else "unknown",
                evidence=evidence,
            )})
    page = result.get("page") if isinstance(result.get("page"), Mapping) else {}
    fetch_ok = page.get("status") == "ok"
    if not fetch_ok:
        status = "error"
    elif any(f.get("status") == "fail" for f in findings):
        status = "partial"
    else:
        status = "ok"
    return attach_envelope(
        result,
        target_kind="site",
        target_id=str(result.get("url") or ""),
        findings=findings,
        status=status,
    )


def enrich_repo_evidence(evidence: MutableMapping[str, Any]) -> dict[str, Any]:
    findings = findings_from_repo_baseline(evidence)
    return attach_envelope(
        evidence,
        target_kind="repo",
        target_id=str(evidence.get("root") or ""),
        findings=findings,
        status=evidence.get("status"),
    )
