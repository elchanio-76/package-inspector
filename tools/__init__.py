from .file_tools import list_directory, read_file, write_file
from .osv_tool import check_osv
from .registry_tool import get_package_info
from .validate_tool import validate_dependencies

TOOL_DISPATCH = {
    "list_directory": list_directory,
    "read_file": read_file,
    "write_file": write_file,
    "check_osv": check_osv,
    "get_package_info": get_package_info,
    "validate_dependencies": validate_dependencies,
}

TOOL_DEFINITIONS = [
    {
        "name": "list_directory",
        "description": (
            "List dependency-related files in a project directory. "
            "Returns file paths and their detected ecosystem (npm/pip/go/unknown). "
            "Use this first to discover what dependency files exist in the project."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path to the project directory",
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "read_file",
        "description": (
            "Read the contents of a dependency file. "
            "Returns the file content as a string. "
            "Use before modifying any file."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path to the file to read",
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": (
            "Write modified content to a dependency file. "
            "Automatically creates a .bak backup of the original. "
            "Use only after reading the file and constructing the full modified content. "
            "Do NOT write lock files (package-lock.json, Pipfile.lock, go.sum)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path to the file to write",
                },
                "content": {
                    "type": "string",
                    "description": "The complete new file content",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "check_osv",
        "description": (
            "Query the OSV.dev vulnerability database for a specific package version. "
            "Returns a list of known vulnerabilities, whether the version is affected, "
            "and the suggested safe (fixed) version. "
            "ecosystem must be 'npm', 'PyPI', or 'Go'. "
            "Call this for every dependency."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "package_name": {
                    "type": "string",
                    "description": (
                        "Package name. For scoped npm packages include the @scope prefix "
                        "(e.g., '@babel/core'). For Go modules use the full module path "
                        "(e.g., 'github.com/foo/bar')."
                    ),
                },
                "version": {
                    "type": "string",
                    "description": "Exact version string to check (e.g., '1.2.3', 'v1.2.3')",
                },
                "ecosystem": {
                    "type": "string",
                    "enum": ["npm", "PyPI", "Go"],
                    "description": "Package ecosystem",
                },
            },
            "required": ["package_name", "version", "ecosystem"],
        },
    },
    {
        "name": "get_package_info",
        "description": (
            "Query the official package registry (npm, PyPI, or Go module proxy) "
            "to check if a specific version is yanked, deprecated, unpublished, or retracted. "
            "Also returns all available stable versions to help suggest safe alternatives. "
            "Call this alongside check_osv for every dependency."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "package_name": {
                    "type": "string",
                    "description": "Package name (for PyPI, will be normalized automatically)",
                },
                "version": {
                    "type": "string",
                    "description": "Specific version to check (optional — omit to get all versions)",
                },
                "ecosystem": {
                    "type": "string",
                    "enum": ["npm", "PyPI", "Go"],
                    "description": "Package ecosystem",
                },
            },
            "required": ["package_name", "ecosystem"],
        },
    },
]


TOOL_DEFINITIONS.append(
    {
        "name": "validate_dependencies",
        "description": (
            "Run a read-only dependency resolution dry-run for a dependency file. "
            "Invokes the ecosystem's own resolver (pip --dry-run, npm install --dry-run, "
            "go mod download) to detect version conflicts BEFORE writing the file. "
            "Call this after constructing the modified file content but before write_file. "
            "Returns success status, any conflict lines, and raw resolver output."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Absolute path to the dependency file to validate "
                    "(requirements.txt, package.json, or go.mod).",
                },
                "ecosystem": {
                    "type": "string",
                    "enum": ["PyPI", "npm", "Go"],
                    "description": "Package ecosystem matching the file type.",
                },
            },
            "required": ["file_path", "ecosystem"],
        },
    }
)


def execute_tool(name: str, inputs: dict) -> dict:
    fn = TOOL_DISPATCH.get(name)
    if fn is None:
        return {"error": f"Unknown tool: {name}"}
    try:
        return fn(**inputs)
    except TypeError as exc:
        return {"error": f"Invalid tool arguments for '{name}': {exc}"}
