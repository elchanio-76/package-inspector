"""Parse go.mod files."""

import re


def parse_go_mod(content: str) -> dict:
    """
    Parse a go.mod file.

    Returns:
        {
            "module": str,
            "go_version": str,
            "dependencies": [...],
            "replacements": [...],
            "exclusions": [...],
            "retractions": [...],
            "parse_error": None | str,
        }
    """
    module_path = ""
    go_version = ""
    deps = []
    replacements = []
    exclusions = []
    retractions = []

    lines = content.splitlines()
    i = 0

    while i < len(lines):
        line = lines[i].strip()

        # Strip inline comments
        if "//" in line:
            comment_part = line[line.index("//"):]
            line = line[:line.index("//")].strip()
        else:
            comment_part = ""

        if not line:
            i += 1
            continue

        # module declaration
        m = re.match(r"^module\s+(\S+)", line)
        if m:
            module_path = m.group(1)
            i += 1
            continue

        # go version
        m = re.match(r"^go\s+([\d.]+)", line)
        if m:
            go_version = m.group(1)
            i += 1
            continue

        # require block
        if line == "require (":
            i += 1
            while i < len(lines):
                inner = lines[i].strip()
                if inner == ")":
                    break
                inner_comment = ""
                if "//" in inner:
                    inner_comment = inner[inner.index("//"):]
                    inner = inner[:inner.index("//")].strip()
                if inner:
                    m = re.match(r"^(\S+)\s+(\S+)", inner)
                    if m:
                        indirect = "indirect" in inner_comment
                        deps.append({
                            "module_path": m.group(1),
                            "version": m.group(2),
                            "indirect": indirect,
                            "pinned": True,  # go.mod always uses exact versions
                            "ecosystem": "Go",
                        })
                i += 1
            i += 1
            continue

        # single-line require
        m = re.match(r"^require\s+(\S+)\s+(\S+)", line)
        if m:
            indirect = "indirect" in comment_part
            deps.append({
                "module_path": m.group(1),
                "version": m.group(2),
                "indirect": indirect,
                "pinned": True,
                "ecosystem": "Go",
            })
            i += 1
            continue

        # replace block
        if line == "replace (":
            i += 1
            while i < len(lines):
                inner = lines[i].strip()
                if inner == ")":
                    break
                if "//" in inner:
                    inner = inner[:inner.index("//")].strip()
                if inner:
                    # "old_module old_version => new_module new_version"
                    # or "old_module => new_module new_version"
                    m = re.match(
                        r"^(\S+)(?:\s+(\S+))?\s+=>\s+(\S+)(?:\s+(\S+))?", inner
                    )
                    if m:
                        replacements.append({
                            "old_module": m.group(1),
                            "old_version": m.group(2),
                            "new_module": m.group(3),
                            "new_version": m.group(4),
                        })
                i += 1
            i += 1
            continue

        # single-line replace
        m = re.match(r"^replace\s+(\S+)(?:\s+(\S+))?\s+=>\s+(\S+)(?:\s+(\S+))?", line)
        if m:
            replacements.append({
                "old_module": m.group(1),
                "old_version": m.group(2),
                "new_module": m.group(3),
                "new_version": m.group(4),
            })
            i += 1
            continue

        # exclude block
        if line == "exclude (":
            i += 1
            while i < len(lines):
                inner = lines[i].strip()
                if inner == ")":
                    break
                if "//" in inner:
                    inner = inner[:inner.index("//")].strip()
                if inner:
                    m = re.match(r"^(\S+)\s+(\S+)", inner)
                    if m:
                        exclusions.append({"module": m.group(1), "version": m.group(2)})
                i += 1
            i += 1
            continue

        # retract block
        if line.startswith("retract"):
            retractions.append({"raw": line})
            i += 1
            continue

        i += 1

    # After parsing, apply replacements to the deps list so the agent checks
    # the actual module being used
    replacement_map = {
        (r["old_module"], r.get("old_version")): r
        for r in replacements
    }
    for dep in deps:
        key = (dep["module_path"], dep["version"])
        key_any = (dep["module_path"], None)
        repl = replacement_map.get(key) or replacement_map.get(key_any)
        if repl:
            dep["replaced_by_module"] = repl["new_module"]
            dep["replaced_by_version"] = repl.get("new_version")

    return {
        "module": module_path,
        "go_version": go_version,
        "dependencies": deps,
        "replacements": replacements,
        "exclusions": exclusions,
        "retractions": retractions,
        "parse_error": None,
    }
