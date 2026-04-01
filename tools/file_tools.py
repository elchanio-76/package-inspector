"""File I/O tools with path-containment safety checks."""

import os
import shutil

# Populated at runtime by agent.py before any tool calls
_project_root: str = ""

DEPENDENCY_FILES = {
    "package.json": "npm",
    "package-lock.json": "npm",
    "requirements.txt": "pip",
    "pyproject.toml": "pip",
    "Pipfile": "pip",
    "Pipfile.lock": "pip",
    "go.mod": "go",
    "go.sum": "go",
}

MAX_FILE_SIZE = 1024 * 1024  # 1 MB


def set_project_root(path: str) -> None:
    global _project_root
    _project_root = os.path.realpath(path)


def _validate_path(path: str) -> str:
    """Resolve path and ensure it stays within the project root."""
    real = os.path.realpath(path)
    if _project_root and not real.startswith(_project_root):
        raise PermissionError(
            f"Path '{path}' is outside the project root '{_project_root}'"
        )
    return real


def list_directory(path: str) -> dict:
    """List dependency-related files in a project directory."""
    try:
        real_path = _validate_path(path)
    except PermissionError as exc:
        return {"error": str(exc)}

    if not os.path.isdir(real_path):
        return {"error": f"Not a directory: {path}"}

    found = []

    def _scan(directory: str, depth: int = 0) -> None:
        if depth > 1:
            return
        try:
            entries = os.listdir(directory)
        except PermissionError:
            return
        for name in sorted(entries):
            full = os.path.join(directory, name)
            if os.path.islink(full):
                continue  # never follow symlinks
            if os.path.isfile(full) and name in DEPENDENCY_FILES:
                found.append({
                    "path": full,
                    "filename": name,
                    "ecosystem": DEPENDENCY_FILES[name],
                })
            elif os.path.isdir(full) and depth == 0 and not name.startswith("."):
                _scan(full, depth + 1)

    _scan(real_path)
    return {"files": found, "count": len(found)}


def read_file(path: str) -> dict:
    """Read a file and return its contents."""
    try:
        real_path = _validate_path(path)
    except PermissionError as exc:
        return {"error": str(exc)}

    if not os.path.isfile(real_path):
        return {"error": f"File not found: {path}"}

    size = os.path.getsize(real_path)
    if size > MAX_FILE_SIZE:
        return {"error": f"File too large ({size} bytes, max {MAX_FILE_SIZE})"}

    try:
        with open(real_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return {"content": content, "size_bytes": size, "path": real_path}
    except OSError as exc:
        return {"error": f"Could not read file: {exc}"}


def write_file(path: str, content: str) -> dict:
    """Write content to a file, creating a .bak backup first."""
    # Refuse to write lock files
    basename = os.path.basename(path)
    if basename in ("package-lock.json", "Pipfile.lock", "go.sum"):
        return {
            "error": (
                f"Refusing to write '{basename}' — lock files are auto-generated. "
                "Modify the corresponding source file instead."
            )
        }

    try:
        real_path = _validate_path(path)
    except PermissionError as exc:
        return {"error": str(exc)}

    # Create backup if file exists
    backup_path = None
    if os.path.isfile(real_path):
        backup_path = real_path + ".bak"
        shutil.copy2(real_path, backup_path)

    # Write atomically via temp file
    tmp_path = real_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, real_path)
    except OSError as exc:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return {"error": f"Could not write file: {exc}"}

    return {
        "written": True,
        "path": real_path,
        "backup_path": backup_path,
        "bytes_written": len(content.encode("utf-8")),
    }
