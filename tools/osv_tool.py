"""Query the OSV.dev vulnerability database."""

from .registry_cache import cached_post

OSV_QUERY_URL = "https://api.osv.dev/v1/query"
OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"


def _parse_fixed_version(vuln: dict) -> str | None:
    """Extract the earliest 'fixed' version from an OSV vulnerability record."""
    fixed_versions = []
    for affected in vuln.get("affected", []):
        for rng in affected.get("ranges", []):
            for event in rng.get("events", []):
                if "fixed" in event:
                    fixed_versions.append(event["fixed"])
    if fixed_versions:
        # Return the first fixed version (they are usually ordered)
        return fixed_versions[0]
    return None


def _parse_severity(vuln: dict) -> str:
    """Extract severity string from an OSV record."""
    # Try CVSS severity
    for sev in vuln.get("severity", []):
        score_str = sev.get("score", "")
        if score_str:
            return score_str
    # Try database_specific
    db_specific = vuln.get("database_specific", {})
    if "severity" in db_specific:
        return str(db_specific["severity"])
    return "UNKNOWN"


def check_osv(package_name: str, version: str, ecosystem: str) -> dict:
    """
    Query OSV.dev for vulnerabilities affecting a specific package version.

    Returns:
        {
            "is_vulnerable": bool,
            "vulnerabilities": [...],
            "suggested_safe_version": str | None,
        }
    """
    payload = {
        "version": version,
        "package": {
            "name": package_name,
            "ecosystem": ecosystem,
        }
    }

    data = cached_post(OSV_QUERY_URL, payload)

    if "error" in data and "_status" not in data:
        return {"error": data["error"], "is_vulnerable": False, "vulnerabilities": []}

    vulns_raw = data.get("vulns", [])

    # Handle pagination (rare for single-version queries but be safe)
    next_token = data.get("next_page_token")
    page = 0
    while next_token and page < 4:
        page_data = cached_post(
            OSV_QUERY_URL,
            {**payload, "page_token": next_token}
        )
        vulns_raw.extend(page_data.get("vulns", []))
        next_token = page_data.get("next_page_token")
        page += 1

    if not vulns_raw:
        return {
            "is_vulnerable": False,
            "vulnerabilities": [],
            "suggested_safe_version": None,
        }

    parsed_vulns = []
    all_fixed = []

    for vuln in vulns_raw:
        fixed = _parse_fixed_version(vuln)
        if fixed:
            all_fixed.append(fixed)

        # Collect explicit affected versions list
        affected_versions = []
        for affected in vuln.get("affected", []):
            affected_versions.extend(affected.get("versions", []))

        parsed_vulns.append({
            "id": vuln.get("id", ""),
            "summary": vuln.get("summary", ""),
            "details": vuln.get("details", "")[:500] if vuln.get("details") else "",
            "severity": _parse_severity(vuln),
            "fixed_version": fixed,
            "affected_versions_sample": affected_versions[:10],
            "published": vuln.get("published", ""),
            "modified": vuln.get("modified", ""),
            "references": [r.get("url", "") for r in vuln.get("references", [])[:3]],
        })

    # Suggest the first fixed version found (OSV orders events chronologically)
    suggested = all_fixed[0] if all_fixed else None

    return {
        "is_vulnerable": True,
        "vulnerabilities": parsed_vulns,
        "suggested_safe_version": suggested,
        "vulnerability_count": len(parsed_vulns),
    }
