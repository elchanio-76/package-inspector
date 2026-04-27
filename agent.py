#!/usr/bin/env python3
"""
Package Inspector Agent
=======================
Scans a software project's dependencies for supply chain attacks, compromised
package versions, and unpinned version specifications.

Usage:
    python agent.py /path/to/project
    python agent.py .                    # scan current directory
    python agent.py --dry-run .          # print report without modifying files
"""

import argparse
import json
import os
import sys
import time

import anthropic

from dotenv import load_dotenv

from prompts import SYSTEM_PROMPT
from tools import TOOL_DEFINITIONS, execute_tool
from tools.file_tools import set_project_root

MODEL = "claude-sonnet-4-6"
MAX_ITERATIONS = 200  # safety stop for runaway loops
MAX_TOKENS_PER_TURN = 8096


def run_agent(project_path: str, dry_run: bool = False, verbose: bool = False) -> str:
    """
    Run the package inspector agent on the given project directory.

    Args:
        project_path: Absolute path to the project directory to scan.
        dry_run:      If True, do not write any modified files (read-only mode).
        verbose:      If True, print tool calls and results to stderr.

    Returns:
        The agent's final security report as a markdown string.
    """
    abs_path = os.path.realpath(project_path)
    if not os.path.isdir(abs_path):
        raise ValueError(f"Not a directory: {project_path}")

    # Configure the project root for path-containment checks in file tools
    set_project_root(abs_path)

    # Load API key from .env file
    load_dotenv()
    if "ANTHROPIC_API_KEY" not in os.environ:
        raise ValueError("ANTHROPIC_API_KEY environment variable not set")

    client = anthropic.Anthropic()

    user_message = f"Analyze the project at: {abs_path}"
    if dry_run:
        user_message += "\n\nIMPORTANT: This is a DRY RUN. Do NOT call write_file. Only read files and generate the security report."

    messages: list[dict] = [{"role": "user", "content": user_message}]

    print(f"[inspector] Scanning project: {abs_path}", file=sys.stderr)
    print(f"[inspector] Model: {MODEL}", file=sys.stderr)
    if dry_run:
        print("[inspector] Mode: DRY RUN (no files will be modified)", file=sys.stderr)
    print("[inspector] Starting analysis...\n", file=sys.stderr)

    start_time = time.time()

    for iteration in range(MAX_ITERATIONS):
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS_PER_TURN,
            system=SYSTEM_PROMPT,
            tools=TOOL_DEFINITIONS,
            messages=messages,
        )

        # Append assistant turn
        messages.append({"role": "assistant", "content": response.content})

        if verbose:
            _print_response_summary(response, iteration)

        # Check token usage and warn if approaching limits
        usage = response.usage
        if hasattr(usage, "input_tokens") and usage.input_tokens > 150_000:
            print(
                f"[inspector] WARNING: Conversation is large "
                f"({usage.input_tokens} input tokens). "
                "Consider scanning smaller projects separately.",
                file=sys.stderr,
            )

        if response.stop_reason == "end_turn":
            # Extract the final text block as the report
            elapsed = time.time() - start_time
            print(
                f"\n[inspector] Analysis complete in {elapsed:.1f}s "
                f"({iteration + 1} iterations)",
                file=sys.stderr,
            )
            for block in response.content:
                if hasattr(block, "type") and block.type == "text":
                    report_text = block.text
                    # Write the security report to disk (unless dry run)
                    if not dry_run:
                        report_path = os.path.join(abs_path, "security_report.md")
                        try:
                            with open(report_path, "w", encoding="utf-8") as f:
                                f.write(report_text)
                            print(
                                f"[inspector] Security report saved to: {report_path}",
                                file=sys.stderr,
                            )
                        except OSError as exc:
                            print(
                                f"[inspector] Warning: could not save report: {exc}",
                                file=sys.stderr,
                            )
                    return report_text
            return "[Agent completed but produced no text output]"

        if response.stop_reason == "max_tokens":
            print(
                "[inspector] WARNING: Response was truncated (max_tokens reached). "
                "The agent will continue from partial output.",
                file=sys.stderr,
            )
            # Fall through — the tool_use blocks before truncation may still be valid.
            # If no tool_use blocks, we need to nudge the model.
            has_tool_use = any(
                hasattr(b, "type") and b.type == "tool_use" for b in response.content
            )
            if not has_tool_use:
                messages.append(
                    {
                        "role": "user",
                        "content": "Please continue your analysis.",
                    }
                )
                continue

        if response.stop_reason not in ("tool_use", "max_tokens"):
            raise RuntimeError(f"Unexpected stop_reason: {response.stop_reason!r}")

        # Collect and execute tool calls
        tool_results = []
        for block in response.content:
            if not (hasattr(block, "type") and block.type == "tool_use"):
                continue

            tool_name = block.name
            tool_input = block.input

            if verbose:
                print(
                    f"  [tool] {tool_name}({json.dumps(tool_input, indent=2)})",
                    file=sys.stderr,
                )
            else:
                print(
                    f"  [tool] {tool_name}({_summarize_input(tool_input)})",
                    file=sys.stderr,
                )

            result = execute_tool(tool_name, tool_input)

            if verbose:
                result_preview = json.dumps(result, indent=2)[:500]
                print(f"  [result] {result_preview}", file=sys.stderr)

            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result),
                }
            )

        if tool_results:
            messages.append({"role": "user", "content": tool_results})

    raise RuntimeError(
        f"Agent exceeded {MAX_ITERATIONS} iterations without completing. "
        "The project may have too many dependencies for a single run."
    )


def _summarize_input(inputs: dict) -> str:
    """One-line summary of tool inputs for non-verbose logging."""
    parts = []
    for key, val in inputs.items():
        if isinstance(val, str) and len(val) > 60:
            val = val[:57] + "..."
        parts.append(f"{key}={val!r}")
    return ", ".join(parts)


def _print_response_summary(response, iteration: int) -> None:
    """Print a summary of a model response turn."""
    text_blocks = sum(
        1 for b in response.content if hasattr(b, "type") and b.type == "text"
    )
    tool_blocks = sum(
        1 for b in response.content if hasattr(b, "type") and b.type == "tool_use"
    )
    usage = response.usage
    print(
        f"[iter {iteration + 1}] stop={response.stop_reason} "
        f"text_blocks={text_blocks} tool_blocks={tool_blocks} "
        f"in={usage.input_tokens} out={usage.output_tokens}",
        file=sys.stderr,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Package Inspector — scan project dependencies for supply chain attacks",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python agent.py /path/to/myproject
  python agent.py .
  python agent.py --dry-run /path/to/myproject
  python agent.py --verbose /path/to/myproject
  python agent.py --output report.md /path/to/myproject
        """,
    )
    parser.add_argument(
        "project",
        nargs="?",
        default=".",
        help="Path to the project directory to scan (default: current directory)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run analysis without modifying any files",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print detailed tool call information",
    )
    parser.add_argument(
        "--output",
        metavar="FILE",
        help="Write the security report to this file (default: security_report.md in project dir)",
    )
    args = parser.parse_args()

    try:
        report = run_agent(
            project_path=args.project,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except anthropic.AuthenticationError:
        print(
            "Error: ANTHROPIC_API_KEY is not set or is invalid.\n"
            "Set the environment variable: export ANTHROPIC_API_KEY=sk-ant-...",
            file=sys.stderr,
        )
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n[inspector] Interrupted by user.", file=sys.stderr)
        sys.exit(130)

    # Print report to stdout
    print(report)

    # Optionally write to a custom output file
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(report)
            print(f"\n[inspector] Report written to: {args.output}", file=sys.stderr)
        except OSError as exc:
            print(f"Warning: could not write output file: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
