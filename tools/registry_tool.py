"""Query npm, PyPI, and Go registries for package version status."""

import re
from .registry_cache import cached_get

NPM_REGISTRY = "https://registry.npmjs.org"
PYPI_REGISTRY = "https://pypi.org/pypi"
GO_PROXY = "https://proxy.golang.org"
GO_SUM_DB = "https://sum.golang.org"


# ---------------------------------------------------------------------------
# npm
# ---------------------------------------------------------------------------

def _check_npm(package_name: str, version: str | None) -> dict:
    """Query the npm registry for a package/version."""
    encoded = package_name.replace("/", "%2F")

    if version:
        # Fetch just the specific version document (much smaller than the packument)
        url = f"{NPM_REGISTRY}/{encoded}/{version}"
        data = cached_get(url)

        if data.get("_not_found"):
            return {
                "exists": False,
                "deprecated": False,
                "deprecated_reason": None,
                "yanked": False,
                "latest_stable": None,
                "available_versions": [],
                "note": f"Version {version} not found on npm registry",
            }
        if "error" in data and "_status" not in data:
            return {"error": data["error"]}

        deprecated_reason = data.get("deprecated")
        return {
            "exists": True,
            "deprecated": bool(deprecated_reason),
            "deprecated_reason": deprecated_reason if isinstance(deprecated_reason, str) else None,
            "yanked": False,  # npm doesn't have a first-class "yank"
            "latest_stable": None,  # not in single-version response
            "available_versions": [],
        }
    else:
        # Fetch packument for all-versions info
        url = f"{NPM_REGISTRY}/{encoded}"
        data = cached_get(url)

        if data.get("_not_found"):
            return {"exists": False, "error": "Package not found on npm"}
        if "error" in data and "_status" not in data:
            return {"error": data["error"]}

        # Check for unpublished package
        time_data = data.get("time", {})
        unpublished = time_data.get("unpublished")

        versions_map = data.get("versions", {})
        available = list(versions_map.keys())
        latest = data.get("dist-tags", {}).get("latest")

        return {
            "exists": True,
            "unpublished": bool(unpublished),
            "unpublished_info": unpublished if isinstance(unpublished, dict) else None,
            "latest_stable": latest,
            "available_versions": available[-20:],  # last 20 versions
            "total_versions": len(available),
        }


# ---------------------------------------------------------------------------
# PyPI
# ---------------------------------------------------------------------------

def _normalize_pypi_name(name: str) -> str:
    """Normalize PyPI package name per PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _check_pypi(package_name: str, version: str | None) -> dict:
    """Query PyPI for a package/version."""
    normalized = _normalize_pypi_name(package_name)

    if version:
        url = f"{PYPI_REGISTRY}/{normalized}/{version}/json"
        data = cached_get(url)

        if data.get("_not_found"):
            return {
                "exists": False,
                "yanked": False,
                "yanked_reason": None,
                "note": f"Version {version} not found on PyPI",
            }
        if "error" in data and "_status" not in data:
            return {"error": data["error"]}

        info = data.get("info", {})
        return {
            "exists": True,
            "yanked": bool(info.get("yanked")),
            "yanked_reason": info.get("yanked_reason"),
            "requires_python": info.get("requires_python"),
            "latest_stable": None,
        }
    else:
        url = f"{PYPI_REGISTRY}/{normalized}/json"
        data = cached_get(url)

        if data.get("_not_found"):
            return {"exists": False, "error": "Package not found on PyPI"}
        if "error" in data and "_status" not in data:
            return {"error": data["error"]}

        info = data.get("info", {})
        releases = data.get("releases", {})

        # Build list of non-yanked versions
        stable_versions = []
        for ver, files in releases.items():
            if files and all(f.get("yanked") for f in files):
                continue  # fully yanked release
            if not any(c.isdigit() for c in ver):
                continue  # skip non-semver like "dev"
            # Skip pre-releases for "latest stable"
            if re.search(r"[a-zA-Z]", ver):
                continue
            stable_versions.append(ver)

        return {
            "exists": True,
            "latest_stable": info.get("version"),
            "available_stable_versions": stable_versions[-20:],
            "total_releases": len(releases),
        }


# ---------------------------------------------------------------------------
# Go
# ---------------------------------------------------------------------------

def _check_go(module_path: str, version: str | None) -> dict:
    """Query the Go module proxy for a module/version."""
    encoded = module_path.replace("/", "%2F").replace("@", "%40")

    if version:
        # Check if the version exists in the module proxy
        # The proxy returns the .info file for a specific version
        url = f"{GO_PROXY}/{encoded}/@v/{version}.info"
        data = cached_get(url)

        if data.get("_not_found"):
            return {
                "exists": False,
                "retracted": False,
                "note": f"Version {version} not found in Go module proxy",
            }
        if "error" in data and "_status" not in data:
            return {"error": data["error"]}

        return {
            "exists": True,
            "retracted": False,  # Retraction is parsed from go.mod `retract` directives
            "version": data.get("Version"),
            "timestamp": data.get("Time"),
        }
    else:
        # List available versions
        url = f"{GO_PROXY}/{encoded}/@v/list"
        try:
            from .registry_cache import get_session
            resp = get_session().get(url, timeout=15)
            if resp.status_code == 404:
                return {"exists": False, "error": "Module not found in Go proxy"}
            if not resp.ok:
                return {"error": f"HTTP {resp.status_code}"}
            versions = [v.strip() for v in resp.text.strip().splitlines() if v.strip()]
            return {
                "exists": True,
                "available_versions": versions[-20:],
                "total_versions": len(versions),
            }
        except Exception as exc:
            return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def get_package_info(package_name: str, ecosystem: str, version: str | None = None) -> dict:
    """
    Query the official registry for a package's version status.
    Returns yanked/deprecated/retracted status and available stable versions.
    """
    if ecosystem == "npm":
        return _check_npm(package_name, version)
    elif ecosystem == "PyPI":
        return _check_pypi(package_name, version)
    elif ecosystem == "Go":
        return _check_go(package_name, version)
    else:
        return {"error": f"Unsupported ecosystem: {ecosystem}"}
