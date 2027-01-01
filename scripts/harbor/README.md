# Terminal-Bench through Harbor, with a local model

To run every harness at once with several attempts (for example on a GPU), see
[`docs/gpu-handoff.md`](../../docs/gpu-handoff.md) and `run_matrix.sh`.

How the second table on the Space's Harnesses page was made. Needs Docker, [Harbor](https://github.com/laude-institute/harbor)
0.30.0 and a llama.cpp `llama-server`.

```bash
# 1. Serve the model (reasoning on, the vendor's sampling).
llama-server -m gemma-4-E4B-qat-q4_0.gguf --alias gemma-4-e4b --port 8091 -c 65536 -np 1 -fa on --jinja \
  --chat-template-kwargs '{"enable_thinking":true}' --temp 1.0 --top-p 0.95 --top-k 64

# 2. Run a harness over the task folders (one attempt each).
export OPENAI_API_KEY=sk-local
URL=http://127.0.0.1:8091/v1
harbor run -p tasks -a pi -m openai/gemma-4-e4b --base-url $URL --api-format openai_chat_completions \
  -e docker -n 1 -o jobs --job-name gemma-4-e4b-pi -y
# goose: the server's address without /v1.
harbor run -p tasks -a goose -m openai/gemma-4-e4b --base-url http://127.0.0.1:8091 --ak context_limit=65536 \
  --ak version=v1.64.0 --api-format openai_chat_completions -e docker -n 1 -o jobs --job-name gemma-4-e4b-goose -y
# mini-swe-agent: LiteLLM needs the context size of a local model.
printf 'model:\n  context_window: 65536\n' > mswea.yaml
harbor run -p tasks -a mini-swe-agent -m openai/gemma-4-e4b --ak config_file=$PWD/mswea.yaml --base-url $URL \
  --api-format openai_chat_completions -e docker -n 1 -o jobs --job-name gemma-4-e4b-mini-swe-agent -y
# opencode: a provider called "openai" makes it use the Responses API, so call it "local". Turn its
# session-naming request off, or it holds up the task on a one-request-at-a-time server.
harbor run -p tasks -a opencode -m local/gemma-4-e4b --base-url $URL --api-format openai_chat_completions \
  --ak 'opencode_config={"agent":{"title":{"disable":true}}}' \
  -e docker -n 1 -o jobs --job-name gemma-4-e4b-opencode -y
# squishy: the Harbor agent in this folder installs squishy from GitHub into each task container.
PYTHONPATH=scripts/harbor harbor run -p tasks --agent squishy_agent:Squishy -m openai/gemma-4-e4b --base-url $URL \
  --api-format openai_chat_completions -e docker -n 1 -o jobs --job-name gemma-4-e4b-squishy -y

# 3. Score every trial with this benchmark's loop detector.
alb harness-board local jobs/*/ --out results/_external/terminal-bench-local.json \
  --name "Terminal-Bench 2.1, 7 tasks" --hardware "4 CPU cores, llama.cpp"
```

`squishy_agent.py` converts squishy's session log (`messages.jsonl`, written every turn) into the
ATIF trajectory the scorer reads, so a trial cut off by the time limit is still scored.
