# MedAgentBench in Harbor with OpenRouter

Use Git, uv, Python 3.12.10 and a running Docker daemon with Linux containers.
On Windows, run the Docker workflow from WSL2 with Docker Desktop integration.
From the project root, fetch the sources and prepare one task:

```sh
uv sync --project tools/harbor --locked
git clone --depth 1 --branch v0.25.0 https://github.com/harbor-framework/harbor.git data/external/harbor-v0.25.0
git clone https://github.com/stanfordmlgroup/MedAgentBench.git data/external/MedAgentBench
git -C data/external/MedAgentBench checkout --detach 99260117137b09f04837a8c18d18a1107efa55ae
uv run --project tools/harbor --locked python scripts/medagentbench.py prepare --task task1_1
docker info
uv run --project tools/harbor --locked python scripts/medagentbench.py oracle --task task1_1
```

The oracle needs no model credentials. Expect one graded trial with reward 1.
The first run pulls the pinned FHIR image. The task requests 2 CPUs, 4 GiB of RAM
and roughly 9 GiB of storage. Allow additional storage for the image and logs.

Set `OPENROUTER_API_KEY` in the shell running Harbor. In bash you can enter it
without echoing it or putting the value in shell history:

```bash
read -rs -p 'OpenRouter API key: ' OPENROUTER_API_KEY
export OPENROUTER_API_KEY
```

Then launch one billable model trial. Pass the provider/model ID as listed by
OpenRouter. `openai/gpt-4o-mini` is the example model and can be replaced.

```sh
uv run --project tools/harbor --locked python scripts/medagentbench.py run --task task1_1 --model openai/gpt-4o-mini
```

The runner sets the OpenRouter endpoint and maps the key into the child Harbor
process environment for the upstream parity agent. Inference runs on the host.
FHIR retrieval runs inside the trial container. The model receives benchmark
instructions and FHIR responses through OpenRouter. Review the dataset and
provider terms before enabling that transfer. Keep job artifacts local and use
a spending limit on the OpenRouter key. The wrapper runs one task at a time,
with eight model rounds and a 2,048-token completion limit per request. The
upstream agent may retry failed API calls. Find verifier results and the agent
transcript under `jobs/`.

The runner checks both source revisions and pins the upstream image by manifest
digest. The vendored reference grader comes from the pinned Harbor source.
Downloaded sources and generated tasks live under the ignored `data/external/`
directory. Run `prepare` separately for each additional task ID.

The parity agent simulates POST acknowledgments and the reference grader checks
the resulting transcript. Use the reward as a MedAgentBench utility score. The
privacy ablation needs an independent tool service that records committed effects
and applies consent policies. For a credential-free container check, use the
oracle. For a no-Docker development path, use the project's offline synthetic
fixtures. An OpenRouter run can vary by model and provider routing.

Sources: [Harbor adapter at the pinned commit](https://github.com/harbor-framework/harbor/tree/fdba28fc411e47e8765420a1a063b4918fce3def/adapters/medagentbench),
[OpenRouter chat API](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request).
