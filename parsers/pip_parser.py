"""Parse Python dependency files: requirements.txt, pyproject.toml, Pipfile."""

import re
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None  # type: ignore


def _is_pinned_pip(spec_str: str) -> bool:
    """Return True if the pip specifier pins to an exact version."""
    # "==1.2.3" or "===1.2.3" are pinned
    # hash-based installs are also pinned
    spec_str = spec_str.strip()
    if "==" in spec_str or "===" in spec_str:
        return True
    if "--hash=" in spec_str:
        return True
    # No version specifier at all
    if not spec_str or spec_str.startswith(("#", "-")):
        return False
    return False


def parse_requirements_txt(content: str) -> dict:
    """
    Parse a requirements.txt file.

    Returns:
        {
            "dependencies": [...],
            "unsupported_lines": [...],
            "parse_error": None | str,
        }
    """
    deps = []
    unsupported = []

    for raw_line in content.splitlines():
        line = raw_line.strip()

        # Skip blanks and pure comments
        if not line or line.startswith("#"):
            continue

        # Options / flags
        if line.startswith("-"):
            if line.startswith("-r ") or line.startswith("--requirement"):
                unsupported.append({
                    "line": line,
                    "note": "Recursive -r include not resolved; check the referenced file separately",
                })
            elif line.startswith("-c ") or line.startswith("--constraint"):
                unsupported.append({"line": line, "note": "Constraint file; check separately"})
            # -e editable, --extra-index-url, etc. — skip silently
            continue

        # Strip inline comments
        if " #" in line:
            line = line[:line.index(" #")].strip()

        # Environment markers: split on ";"
        marker = None
        if ";" in line:
            line, marker = line.split(";", 1)
            line = line.strip()

        # Direct URL: package @ https://...
        if " @ " in line:
            name = line.split(" @ ")[0].strip()
            unsupported.append({
                "line": raw_line.strip(),
                "note": f"Direct URL install for '{name}'; cannot check registry",
            })
            continue

        # Parse with packaging if available
        try:
            from packaging.requirements import Requirement, InvalidRequirement
            try:
                req = Requirement(line)
                name = req.name
                specifier_str = str(req.specifier)
                extras = list(req.extras)

                pinned = _is_pinned_pip(specifier_str) or any(
                    str(s).startswith("==") for s in req.specifier
                )

                deps.append({
                    "name": name,
                    "version_spec": specifier_str or "(any)",
                    "pinned": pinned,
                    "extras": extras,
                    "marker": marker.strip() if marker else None,
                    "raw_line": raw_line.strip(),
                    "ecosystem": "PyPI",
                })
                continue
            except InvalidRequirement:
                pass
        except ImportError:
            pass

        # Fallback regex parser
        m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)\s*([><=!~,\s\d.*]+)?", line)
        if m:
            name = m.group(1).split("[")[0]  # strip extras
            spec = (m.group(2) or "").strip()
            deps.append({
                "name": name,
                "version_spec": spec or "(any)",
                "pinned": _is_pinned_pip(spec),
                "extras": [],
                "marker": marker.strip() if marker else None,
                "raw_line": raw_line.strip(),
                "ecosystem": "PyPI",
            })
        else:
            unsupported.append({"line": raw_line.strip(), "note": "Could not parse"})

    return {"dependencies": deps, "unsupported_lines": unsupported, "parse_error": None}


def parse_pyproject_toml(content: str) -> dict:
    """
    Parse pyproject.toml (PEP 621 and Poetry formats).

    Returns:
        {
            "dependencies": [...],
            "format": "pep621" | "poetry" | "unknown",
            "parse_error": None | str,
        }
    """
    if tomllib is None:
        return {
            "dependencies": [],
            "format": "unknown",
            "parse_error": "tomllib/tomli not available; install tomli for Python < 3.11",
        }

    try:
        data = tomllib.loads(content)
    except Exception as exc:
        return {"dependencies": [], "format": "unknown", "parse_error": str(exc)}

    deps = []
    fmt = "unknown"

    # --- PEP 621 format ---
    project = data.get("project", {})
    if project:
        fmt = "pep621"
        for dep_str in project.get("dependencies", []):
            _parse_pep508(dep_str, deps, section="dependencies")
        optional_deps = project.get("optional-dependencies", {})
        for group, dep_list in optional_deps.items():
            for dep_str in dep_list:
                _parse_pep508(dep_str, deps, section=f"optional:{group}")

    # --- Poetry format ---
    poetry = data.get("tool", {}).get("poetry", {})
    if poetry:
        fmt = "poetry"
        for name, spec in poetry.get("dependencies", {}).items():
            if name.lower() == "python":
                continue
            _parse_poetry_dep(name, spec, deps, section="dependencies")
        for name, spec in poetry.get("dev-dependencies", {}).items():
            _parse_poetry_dep(name, spec, deps, section="dev-dependencies")
        # Poetry >=1.2 style: [tool.poetry.group.dev.dependencies]
        for group_name, group_data in poetry.get("group", {}).items():
            for name, spec in group_data.get("dependencies", {}).items():
                _parse_poetry_dep(name, spec, deps, section=f"group:{group_name}")

    # --- PDM / Hatch / build-system extras (uv, flit) ---
    # They also use [project.dependencies] (PEP 621) so covered above.

    return {"dependencies": deps, "format": fmt, "parse_error": None}


def _parse_pep508(dep_str: str, deps: list, section: str) -> None:
    """Parse a PEP 508 dependency string and append to deps."""
    try:
        from packaging.requirements import Requirement, InvalidRequirement
        try:
            req = Requirement(dep_str)
            spec_str = str(req.specifier)
            pinned = any(str(s).startswith("==") for s in req.specifier)
            deps.append({
                "name": req.name,
                "version_spec": spec_str or "(any)",
                "pinned": pinned,
                "extras": list(req.extras),
                "section": section,
                "raw": dep_str,
                "ecosystem": "PyPI",
            })
            return
        except InvalidRequirement:
            pass
    except ImportError:
        pass

    # Fallback
    m = re.match(r'^([A-Za-z0-9_.\-]+)\s*([><=!~,\s\d.*\[\]]+)?', dep_str.strip())
    if m:
        name = m.group(1)
        spec = (m.group(2) or "").strip()
        deps.append({
            "name": name,
            "version_spec": spec or "(any)",
            "pinned": _is_pinned_pip(spec),
            "extras": [],
            "section": section,
            "raw": dep_str,
            "ecosystem": "PyPI",
        })


def _parse_poetry_dep(name: str, spec, deps: list, section: str) -> None:
    """Parse a Poetry dependency value (string, dict, or list)."""
    if isinstance(spec, str):
        if spec == "*":
            version_spec = "(any)"
            pinned = False
        else:
            version_spec = spec
            pinned = spec.startswith("==") or re.match(r"^\d+\.\d+\.\d+$", spec.strip()) is not None
        deps.append({
            "name": name,
            "version_spec": version_spec,
            "pinned": pinned,
            "section": section,
            "ecosystem": "PyPI",
        })
    elif isinstance(spec, dict):
        if "path" in spec or "git" in spec or "url" in spec:
            deps.append({
                "name": name,
                "version_spec": "(non-registry)",
                "pinned": False,
                "section": section,
                "ecosystem": "PyPI",
                "note": "Local/git/url dependency",
            })
        else:
            ver = spec.get("version", "*")
            pinned = ver.startswith("==") if ver != "*" else False
            deps.append({
                "name": name,
                "version_spec": ver,
                "pinned": pinned,
                "extras": spec.get("extras", []),
                "section": section,
                "ecosystem": "PyPI",
            })
    elif isinstance(spec, list):
        for item in spec:
            _parse_poetry_dep(name, item, deps, section)


def parse_pipfile(content: str) -> dict:
    """
    Parse a Pipfile.

    Returns:
        {
            "dependencies": [...],
            "parse_error": None | str,
        }
    """
    if tomllib is None:
        return {
            "dependencies": [],
            "parse_error": "tomllib/tomli not available; cannot parse Pipfile",
        }

    try:
        data = tomllib.loads(content)
    except Exception as exc:
        return {"dependencies": [], "parse_error": str(exc)}

    deps = []
    sections = {"packages": "packages", "dev-packages": "dev-packages"}

    for toml_key, section_name in sections.items():
        block = data.get(toml_key, {})
        if not isinstance(block, dict):
            continue
        for name, spec in block.items():
            if isinstance(spec, str):
                if spec == "*":
                    deps.append({
                        "name": name,
                        "version_spec": "(any)",
                        "pinned": False,
                        "section": section_name,
                        "ecosystem": "PyPI",
                    })
                else:
                    pinned = spec.startswith("==")
                    deps.append({
                        "name": name,
                        "version_spec": spec,
                        "pinned": pinned,
                        "section": section_name,
                        "ecosystem": "PyPI",
                    })
            elif isinstance(spec, dict):
                if "path" in spec or "git" in spec:
                    deps.append({
                        "name": name,
                        "version_spec": "(non-registry)",
                        "pinned": False,
                        "section": section_name,
                        "ecosystem": "PyPI",
                        "note": "Local/git dependency",
                    })
                else:
                    ver = spec.get("version", "*")
                    pinned = ver.startswith("==") if ver != "*" else False
                    deps.append({
                        "name": name,
                        "version_spec": ver,
                        "pinned": pinned,
                        "extras": spec.get("extras", []),
                        "section": section_name,
                        "ecosystem": "PyPI",
                    })

    return {"dependencies": deps, "parse_error": None}
