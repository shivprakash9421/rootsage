# RootSage

Evidence-verified root cause analysis for Kubernetes incidents.

When a cloud application fails, RootSage inspects pods, events, logs and configuration, then reports the root cause **with proof that code has checked against the raw data**. If the proof is missing, it hands the incident to a human instead of guessing.

> Status: Level 3 of 6. Work in progress.

## How it works

```mermaid
flowchart LR
    A[Incident snapshot] --> B[Investigator: rules or LLM agent]
    B <--> C[Read-only tools]
    B <-. hints, never proof .-> K[(Runbooks and past incidents)]
    C --> D[(Evidence store: E1, E2, ...)]
    B --> E{Verifier}
    D --> E
    E -->|every quote is real| F[Root cause with proof]
    E -->|proof missing| G[Escalate to human]
```

- **Tools** replay recorded incidents, so no live cluster is needed and every run sees the same data.
- **Evidence store** gives each tool result an id that a diagnosis must cite.
- **Verifier** is plain Python. It rejects quotes that do not exist in the cited result.
- **Knowledge search (RAG)** lets the agent look up runbooks and past incidents by keyword (BM25), embeddings, or both. Results are hints: the verifier refuses them as proof.
- **Investigators** are interchangeable: a rule-based baseline and a single LLM agent.

## Quick start

Needs Python 3.11+ and Git. The core has no third-party dependencies.

```bash
python scripts/get_data.py
python -m rootsage investigate boutique/runtime/9 --show-answer
python -m rootsage eval --system boutique
```

### Use the LLM agent

Works with any OpenAI-compatible API that supports tool calling. Copy `.env.example` to `.env`, choose one option and run:

```bash
python -m rootsage investigate boutique/runtime/9 --engine llm --show-answer
python -m rootsage eval --engine llm --system boutique --limit 5
```

Give the agent knowledge with `--rag runbooks` or `--rag all` (adds past incidents), and try the search by hand:

```bash
python -m rootsage investigate trainticket/runtime/84 --engine llm --rag runbooks --show-answer
python -m rootsage search "cannot log in to database"
python -m rootsage retrieval --split dev
```

Let a team of agents (LangGraph) investigate instead of one agent (needs `pip install -r requirements.txt`):

```bash
python -m rootsage investigate trainticket/runtime/81 --engine team --rag runbooks --show-answer
```

Let a second agent try to disprove each diagnosis (see [docs/level-4.md](docs/level-4.md): in a direct test on 24 development cases, the blind reviewer caught 24 of 24 wrong claims with 2 false alarms; its effect on full investigations is not measured yet):

```bash
python -m rootsage investigate trainticket/runtime/9 --engine llm --rag runbooks --challenge --show-answer
```

Use the same read-only tools from any app that supports MCP (needs `pip install -r requirements.txt`):

```bash
python -m rootsage try-mcp trainticket/runtime/84     # start the server and list its tools
python -m rootsage serve-mcp trainticket/runtime/84   # the server itself, over stdio
```

- **Gemini API** is quick to set up and has a free tier. Prompts leave your machine, so use it only with public data such as this benchmark.
- **[Ollama](https://ollama.com)** keeps logs on your machine: `ollama pull qwen3.5:4b`. Its default context window can be too short for an investigation. If the agent forgets earlier results, set `OLLAMA_CONTEXT_LENGTH=16384` and restart Ollama.

### Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Results

Rule-based baseline on the runtime faults of [Cloud-OpsBench](https://github.com/LLM4Ops/Cloud-OpsBench):

| System | Cases | Correct | Confidently wrong | Escalated |
|---|---:|---:|---:|---:|
| Online Boutique (rules were written on this) | 45 | 95.6% | 0.0% | 4.4% |
| Train-Ticket (not looked at while writing rules) | 96 | 0.0% | 2.1% | 97.9% |

The rules do not transfer. Train-Ticket has different faults, such as database and port conflicts, and none of the rules cover them. This is the gap the LLM agent has to close. **LLM agent** with `gemini-3.5-flash-lite` on the dev split, two cases per root cause:

| Same 24 dev cases | Correct | Confidently wrong | Escalated | API requests |
|---|---:|---:|---:|---:|
| Rules | 11 (45.8%) | 1 (4.2%) | 12 (50.0%) | 0 |
| LLM agent | 21 (87.5%) | 3 (12.5%) | 0 (0.0%) | 141 |
| LLM agent + runbooks (RAG) | 23 (95.8%) | 0 (0.0%) | 1 (4.2%) | 150 |

These are development numbers, one run per setting. The agent's guards were designed after seeing 12 of these cases, so expect lower scores on new incidents. The 93 held-out test cases have not been used with the LLM yet.

**One agent or a team?** Measured later, with vector search and an improved quote check:

| Same 24 dev cases, runbooks, vector search | Correct | Confidently wrong | Escalated | API requests |
|---|---:|---:|---:|---:|
| Single agent | 22 (91.7%) | 1 (4.2%) | 1 (4.2%) | 165 |
| Agent team (LangGraph) | 22 (91.7%) | 0 (0.0%) | 2 (8.3%) | 312 |

The team was as accurate, made one confident mistake fewer and used 1.9 times the requests, so the single agent stays the default. See [docs/level-3.md](docs/level-3.md).

**Retrieval quality** on 93 held-out cases, without an LLM. Vector search (`gemini-embedding-001`) was chosen on the dev split and is the default when an embedding model is set:

| Knowledge | Search | hit@1 | hit@3 | MRR |
|---|---|---:|---:|---:|
| Runbooks | keyword | 84.9% | 91.4% | 0.88 |
| Runbooks | vector | 88.2% | 97.8% | 0.93 |
| Runbooks | hybrid | 90.3% | 95.7% | 0.92 |
| Runbooks + 24 past incidents | vector | 95.7% | 97.8% | 0.97 |

The agent results above used keyword search. The last row is optimistic: 80 of the 93 cases show the same abnormal wording as a remembered incident, because the benchmark repeats each fault on many services. Details are in [docs/level-2.md](docs/level-2.md).

## Known limitations

- The verifier proves that a quote is real, not that it is enough. In `trainticket/runtime/81` the readiness probe really did fail, but the cause was a sidecar holding the port.
- Keyword search confuses liveness and readiness runbooks, which share most words.
- Only the 12 runtime root causes are covered, out of 57 in the benchmark.

## Roadmap

1. Baseline, tools, single agent, verifier
2. RAG over runbooks and past incidents
3. **Multi-agent workflow with LangGraph, and tools served over MCP** (this version)
4. Challenger agent that looks for evidence against the diagnosis
5. Full evaluation: accuracy, confidently wrong rate, cost, latency
6. FastAPI service, dashboard, human approval, Docker

## Data

Incidents come from Cloud-OpsBench (Wang et al., 2026, [arXiv:2603.00468](https://arxiv.org/abs/2603.00468)), released under the MIT License. The download script pins one commit so that scores stay comparable.
