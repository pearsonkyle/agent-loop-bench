"""Harbor agent for squishy (github.com/pearsonkyle/squishy), run headless in the task container.

squishy keeps its session as OpenAI-style messages in messages.jsonl, appended each turn, so a
trial cut off by the time limit still leaves its steps. After the run they are converted to the
ATIF steps agent_loop_bench.atif scores.
"""
import json
import shlex
from pathlib import Path
from typing import override

from harbor.agents.agent_auth_resolution import ModelConnectionSpec
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat

SOURCE = "squishy @ https://github.com/pearsonkyle/squishy/archive/refs/heads/main.tar.gz"
PY = "3.12"


def messages_to_atif(messages: list[dict]) -> dict:
    """OpenAI chat messages -> ATIF-shaped document (agent steps with their tool results)."""
    steps: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "assistant":
            calls = []
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {"_raw": args}
                calls.append({"tool_call_id": c.get("id") or "", "function_name": fn.get("name") or "",
                              "arguments": args if isinstance(args, dict) else {"_raw": args}})
            steps.append({"step_id": len(steps) + 1, "source": "agent", "message": m.get("content") or "",
                          "reasoning_content": m.get("reasoning_content") or None,
                          "tool_calls": calls, "observation": {"results": []}})
        elif role == "tool" and steps and steps[-1]["source"] == "agent":
            steps[-1]["observation"]["results"].append(
                {"source_call_id": m.get("tool_call_id"), "content": m.get("content")})
        elif role in ("user", "system"):
            steps.append({"step_id": len(steps) + 1, "source": role, "message": m.get("content") or ""})
    return {"schema_version": "ATIF-v1.4", "agent": {"name": "squishy"}, "steps": steps}


class Squishy(BaseInstalledAgent):
    capabilities = AgentCapabilities(base_url=True)
    MODEL_CONNECTION = ModelConnectionSpec(
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS],
        base_url_destination_names={ModelApiFormat.OPENAI_CHAT_COMPLETIONS: "SQUISHY_BASE_URL"},
    )

    @staticmethod
    @override
    def name() -> str:
        return "squishy"

    @override
    def get_version_command(self) -> str | None:
        return None

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        await self.ensure_system_dependencies(environment, ("curl", "bash", "git"))
        await self.exec_as_agent(environment, command=(
            "set -euo pipefail; "
            "if ! command -v uv >/dev/null 2>&1; then curl -LsSf https://astral.sh/uv/install.sh | sh; fi && "
            'export PATH="$HOME/.local/bin:$PATH" && '
            f"uv python install {PY} && uv tool install --python {PY} {shlex.quote(SOURCE)} && "
            "squishy --help >/dev/null"))

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        files = sorted(Path(self.logs_dir).glob("sessions/*/messages.jsonl"))
        if not files:
            return
        messages = []
        for line in files[-1].read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                messages.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        (Path(self.logs_dir) / "trajectory.json").write_text(json.dumps(messages_to_atif(messages)))

    @override
    @with_prompt_template
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        access = self.model_connection
        model = (self.model_name or "").split("/", 1)[-1]
        env = {"SQUISHY_API_KEY": access.api_key or "sk-local", "NO_COLOR": "1", "TERM": "dumb"}
        base = access.execution_base_url or ""
        await self.exec_as_agent(environment, env=env, command=(
            'export PATH="$HOME/.local/bin:$PATH"; '
            f"squishy --yolo --thinking --base-url {shlex.quote(base)} --model {shlex.quote(model)} "
            "--session-dir /logs/agent/sessions --max-turns 200 --context-window 65536 "
            f"-m {shlex.quote(instruction)} 2>&1 | stdbuf -oL tee /logs/agent/squishy.txt"))
