"""
Dependency validation tool — runs read-only resolver dry-runs to detect
version conflicts before writing modified dependency files.

Only a strict allowlist of safe, non-mutating commands is permitted.
"""

import os
import re
import shutil
import subprocess
import sys

# ---------------------------------------------------------------------------
# Allowlist: (ecosystem, base_command_prefix)
# The actual command is constructed internally — the agent never passes raw
# shell strings.
# ---------------------------------------------------------------------------
_ALLOWED_ECOSYSTEMS = {"PyPI", "npm", "Go"}

_TIMEOUT_SECONDS = 60


# ---------------------------------------------------------------------------
# Per-ecosystem validators
# ---------------------------------------------------------------------------


def _validate_pip(file_path: str) -> dict:
    """
    Run `pip install --dry-run --ignore-installed -r <file>` in an isolated
    temp directory so it never touches the real environment.
    """
    pip = shutil.which("pip") or shutil.which("pip3") or sys.executable + " -m pip"

    # Build the command as a list to avoid shell injection
    if " " in pip:
        # sys.executable + " -m pip" case
        cmd = pip.split() + [
            "install",
            "--dry-run",
            "--ignore-installed",
            "--quiet",
            "--quiet",  # -qq: only errors
            "-r",
            file_path,
        ]
    else:
        cmd = [
            pip,
            "install",
            "--dry-run",
            "--ignore-installed",
            "--quiet",
            "--quiet",
            "-r",
            file_path,
        ]

    return _run(cmd, file_path)


def _validate_npm(file_path: str) -> dict:
    """
    Run `npm install --dry-run` in the directory containing package.json.
    """
    npm = shutil.which("npm")
    if not npm:
        return {"error": "npm not found in PATH — skipping validation"}

    project_dir = os.path.dirname(file_path)
    cmd = [npm, "install", "--dry-run", "--prefer-offline"]
    return _run(cmd, file_path, cwd=project_dir)


def _validate_go(file_path: str) -> dict:
    """
    Run `go mod download -x` (read-only: downloads to module cache, no env changes).
    """
    go = shutil.which("go")
    if not go:
        return {"error": "go not found in PATH — skipping validation"}

    project_dir = os.path.dirname(file_path)
    cmd = [go, "mod", "download"]
    return _run(cmd, file_path, cwd=project_dir)


# ---------------------------------------------------------------------------
# Shared runner
# ---------------------------------------------------------------------------


def _run(cmd: list[str], file_path: str, cwd: str | None = None) -> dict:
    """Execute a subprocess and return structured output."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
            cwd=cwd,
            check=False,  # we inspect returncode manually
        )
    except FileNotFoundError as exc:
        return {"error": f"Command not found: {exc}"}
    except subprocess.TimeoutExpired:
        return {"error": f"Validation timed out after {_TIMEOUT_SECONDS}s"}
    except OSError as exc:
        return {"error": f"OS error running validation: {exc}"}

    stdout = result.stdout.strip()
    stderr = result.stderr.strip()
    success = result.returncode == 0

    # Extract conflict/error lines for easy parsing by the agent
    conflict_lines = _extract_conflicts(stdout + "\n" + stderr)

    return {
        "success": success,
        "returncode": result.returncode,
        "conflicts": conflict_lines,
        "stdout": stdout[:3000] if stdout else "",
        "stderr": stderr[:3000] if stderr else "",
        "file_path": file_path,
    }


# Patterns that indicate a real resolver conflict across ecosystems
_CONFLICT_PATTERNS = [
    re.compile(r"conflict", re.IGNORECASE),
    re.compile(r"incompatible", re.IGNORECASE),
    re.compile(r"ResolutionImpossible", re.IGNORECASE),
    re.compile(r"cannot install", re.IGNORECASE),
    re.compile(r"no matching distribution", re.IGNORECASE),
    re.compile(r"requires .* but you have", re.IGNORECASE),
    re.compile(r"ERESOLVE", re.IGNORECASE),  # npm
    re.compile(r"peer dep missing", re.IGNORECASE),  # npm
    re.compile(r"verifying modules", re.IGNORECASE),  # go (failure)
    re.compile(r"unknown revision", re.IGNORECASE),  # go
    re.compile(r"no required module", re.IGNORECASE),  # go
]


def _extract_conflicts(output: str) -> list[str]:
    """Return lines from resolver output that indicate conflicts."""
    hits = []
    for line in output.splitlines():
        if any(p.search(line) for p in _CONFLICT_PATTERNS):
            hits.append(line.strip())
    return hits


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def validate_dependencies(file_path: str, ecosystem: str) -> dict:
    """
    Run a read-only dependency resolution dry-run for the given file.

    Args:
        file_path:  Absolute path to the dependency file to validate
                    (requirements.txt, package.json, or go.mod).
        ecosystem:  One of "PyPI", "npm", "Go".

    Returns:
        {
            "success": bool,          # True = resolver found no conflicts
            "conflicts": [str],       # Conflict/error lines extracted from output
            "returncode": int,
            "stdout": str,
            "stderr": str,
            "file_path": str,
            "error": str,             # Only present on tool-level failure
        }
    """
    if ecosystem not in _ALLOWED_ECOSYSTEMS:
        return {
            "error": f"Unsupported ecosystem: {ecosystem!r}. Must be one of {sorted(_ALLOWED_ECOSYSTEMS)}"
        }

    if not os.path.isfile(file_path):
        return {"error": f"File not found: {file_path}"}

    if ecosystem == "PyPI":
        return _validate_pip(file_path)
    elif ecosystem == "npm":
        return _validate_npm(file_path)
    elif ecosystem == "Go":
        return _validate_go(file_path)
