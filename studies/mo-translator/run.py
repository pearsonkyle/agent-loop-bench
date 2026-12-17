"""Run a fixed, shell-free MCP study with a local llama-server."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen

from agent_loop_bench import cli
from agent_loop_bench.harnesses import (
    HARNESSES,
    MCP_NOTE,
    Harness,
    McpClient,
    _bare_loop,
    _fn,
    mcp_function_tools,
    workspace_tools,
)


def run_mcp(prompt, ws, url, cfg):
    if cfg.mcp is None:
        raise ValueError("This study requires an MCP task")
    write = workspace_tools(ws, cfg.tool_timeout)["write_file"]

    def answer(path, content):
        if path not in ("answer.txt", "./answer.txt"):
            return "Only answer.txt is available."
        return write("answer.txt", content)

    with McpClient(cfg.mcp) as client:
        tools, declared = mcp_function_tools(client, cfg.mcp)
        tools["write_file"] = answer
        declared.append(
            _fn("write_file", "Write your answer to answer.txt.", path="answer.txt", content="The full answer.")
        )
        system = (
            "Complete the request using the tools. When done or blocked, reply briefly without a tool call."
            + MCP_NOTE.format(server=cfg.mcp.server, prefix=cfg.mcp.tool_name(""))
        )
        return _bare_loop(prompt, url, cfg, system, tools, declared)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("model", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--port", type=int, default=49558)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    with args.model.open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    HARNESSES["mo-mcp"] = Harness("mo-mcp", run_mcp, lambda cfg: None, "MCP plus answer.txt", mcp=True)
    base = f"http://127.0.0.1:{args.port}"
    cmd = [
        os.environ.get("LLAMA_SERVER", "llama-server"),
        "-m",
        str(args.model),
        "-c",
        "32768",
        "-np",
        "1",
        "--host",
        "127.0.0.1",
        "--port",
        str(args.port),
        "--jinja",
        "--alias",
        "mo",
        "--no-warmup",
    ]
    opts = [
        "--model",
        "mo",
        "--suite",
        "mcp",
        "--harness",
        "mo-mcp",
        "--samples",
        "1",
        "--concurrency",
        "1",
        "--attempt-timeout",
        "900",
        "--max-turns",
        "12",
        "--max-tokens",
        "384",
        "--seed",
        "42",
        "--extra-body",
        json.dumps({"temperature": 0, "chat_template_kwargs": {"enable_thinking": False}}),
    ]
    contract = dict(sha256=sha, options=opts, script=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    record = args.out / "study.json"
    if record.exists() and json.loads(record.read_text()) != contract:
        raise ValueError("Changed study or model. Choose a new output folder.")
    record.write_text(json.dumps(contract, indent=2))
    with (args.out / "server.log").open("a") as log, subprocess.Popen(cmd, stdout=log, stderr=log) as server:
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("Model server failed")
                try:
                    with urlopen(base + "/health", timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Model server not ready")
            return cli.main(["run", "--base-url", base + "/v1", "--label", "mo", "--out", str(args.out), *opts])
        finally:
            server.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
