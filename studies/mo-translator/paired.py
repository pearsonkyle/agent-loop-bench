"""Bilingual MCP probe. Reuse the original restricted tools without changing its frozen runner."""

import sys

from run import run_mcp

from agent_loop_bench import cli
from agent_loop_bench.harnesses import HARNESSES, Harness


def main():
    if len(sys.argv) != 4:
        raise SystemExit("Usage: python studies/mo-translator/paired.py MODEL.gguf OUTPUT_ROOT LABEL")
    model, root, label = sys.argv[1:]
    HARNESSES["mo-mcp"] = Harness("mo-mcp", run_mcp, lambda cfg: None, "MCP plus answer.txt", mcp=True)
    return cli.main(
        [
            "run",
            "--paired-zh",
            "--gguf",
            model,
            "--out",
            root,
            "--label",
            label,
            "--suite",
            "mcp",
            "--harness",
            "mo-mcp",
            "--samples",
            "1",
            "--attempt-timeout",
            "900",
            "--max-turns",
            "12",
            "--max-tokens",
            "384",
            "--seed",
            "42",
            "--context-window",
            "32768",
            "--extra-body",
            '{"temperature":0,"chat_template_kwargs":{"enable_thinking":false}}',
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
