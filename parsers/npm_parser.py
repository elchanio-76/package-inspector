"""Parse npm package.json and package-lock.json files."""

import json
import re


# Version spec patterns considered "unpinned"
_UNPINNED_PATTERNS = re.compile(
    r"^(\^|~|>=|>|<=|<|\*|latest|next|beta|alpha|canary|x\.x|x)"
)


def _is_pinned(spec: str) -> bool:
    """Return True if the version spec is a pinned exact version."""
    if not spec:
        return False
    spec = spec.strip()
    # Local / git / URL deps — not registry versions
    if spec.startswith(("file:", "git+", "git://", "github:", "bitbucket:", "http://", "https://")):
        return False
    # workspace: protocol (monorepo)
    if spec.startswith("workspace:"):
        return False
    if _UNPINNED_PATTERNS.match(spec):
        return False
    # Pure semver like "1.2.3" or "=1.2.3"
    clean = spec.lstrip("=")
    # Must look like N.N.N (may have pre-release/build metadata)
    if re.match(r"^\d+\.\d+\.\d+", clean):
        return True
    return False


def _classify_spec(spec: str) -> str:
    """Return 'pinned', 'unpinned', 'local', or 'git'."""
    if not spec:
        return "unpinned"
    spec = spec.strip()
    if spec.startswith(("file:", "workspace:")):
        return "local"
    if spec.startswith(("git+", "git://", "github:", "bitbucket:", "http://", "https://")):
        return "git"
    return "pinned" if _is_pinned(spec) else "unpinned"


def parse_package_json(content: str) -> dict:
    """
    Parse a package.json file.

    Returns:
        {
            "dependencies": [...],
            "parse_error": None | str,
        }
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        return {"dependencies": [], "parse_error": str(exc)}

    deps = []
    sections = [
        "dependencies",
        "devDependencies",
        "peerDependencies",
        "optionalDependencies",
    ]

    for section in sections:
        block = data.get(section, {})
        if not isinstance(block, dict):
            continue
        for name, spec in block.items():
            if not isinstance(spec, str):
                continue
            # Handle npm aliases: "npm:real-package@1.2.3"
            real_name = name
            real_spec = spec
            if spec.startswith("npm:"):
                # e.g. "npm:@scope/pkg@1.2.3"
                alias_target = spec[4:]
                at_idx = alias_target.rfind("@")
                if at_idx > 0:
                    real_name = alias_target[:at_idx]
                    real_spec = alias_target[at_idx + 1:]

            deps.append({
                "name": real_name,
                "alias": name if real_name != name else None,
                "version_spec": real_spec,
                "spec_type": _classify_spec(real_spec),
                "section": section,
                "ecosystem": "npm",
            })

    return {"dependencies": deps, "parse_error": None}


def parse_package_lock(content: str) -> dict:
    """
    Parse package-lock.json to extract exact resolved versions.

    Returns:
        {
            "exact_versions": {"package-name": "1.2.3", ...},
            "lockfile_version": int,
            "parse_error": None | str,
        }
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        return {"exact_versions": {}, "lockfile_version": 0, "parse_error": str(exc)}

    lockfile_version = data.get("lockfileVersion", 1)
    exact = {}

    if lockfile_version >= 2:
        # v2/v3: "packages" map with keys like "node_modules/foo"
        packages = data.get("packages", {})
        for path_key, pkg_data in packages.items():
            if path_key == "":  # root package
                continue
            # Extract package name from path key
            name = path_key
            if name.startswith("node_modules/"):
                name = name[len("node_modules/"):]
            # Handle nested: "node_modules/foo/node_modules/bar" -> "bar"
            if "/node_modules/" in name:
                name = name.rsplit("/node_modules/", 1)[1]
            version = pkg_data.get("version", "")
            if version:
                exact[name] = version
    else:
        # v1: "dependencies" map
        def _extract_v1(deps_map: dict, prefix: str = "") -> None:
            for name, pkg_data in deps_map.items():
                if not isinstance(pkg_data, dict):
                    continue
                version = pkg_data.get("version", "")
                if version:
                    exact[name] = version
                nested = pkg_data.get("dependencies", {})
                if nested:
                    _extract_v1(nested, prefix + name + "/")

        _extract_v1(data.get("dependencies", {}))

    return {
        "exact_versions": exact,
        "lockfile_version": lockfile_version,
        "parse_error": None,
    }
