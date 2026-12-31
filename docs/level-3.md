# Level 3: MCP tools and a team of agents

Step 1 is the MCP server, step 2 the agent team with LangGraph, and step 3 compares the team with the single agent.

## Step 1: MCP

Before USB, every device needed its own plug. AI tools had the same problem: each app needed its own code for each tool. **MCP (Model Context Protocol)** is the common plug. A server offers tools, and any app that speaks MCP can use them.

| USB | MCP | RootSage |
|---|---|---|
| Device | Server | `rootsage/mcp_server.py` |
| Computer | Host or client | `rootsage/mcp_client.py`, or another AI app |
| Plug and cable | Transport | stdio: the two programs talk through text input and output |
| "I am a keyboard" | Tool list | `list_pods`, `get_error_logs`, ... |

What happens when you run `try-mcp`:

1. The client starts the server as a separate program.
2. The client asks which tools exist. The server answers with names, descriptions and inputs.
3. The client calls a tool. The server replies with the result and its evidence id.

```bash
python -m rootsage try-mcp trainticket/runtime/84
python -m rootsage try-mcp trainticket/runtime/84 --tool get_error_logs --service ts-gateway-service
```

Design choices:

- **The tools were not rewritten.** The server is a thin layer over `tools.py`, so our agent and other apps get the same data.
- **Every tool is read-only** and marked as such. An AI cannot change the cluster through this server.
- **The verifier is a tool too** (`check_diagnosis`), so other apps can check their proof.
- **The server never holds the answer.** It loads the incident, not the ground truth.

## Step 2: a team of agents

One doctor who also runs the lab and reads every textbook will miss things. A hospital gives each person one job, and a senior doctor combines the results.

```mermaid
flowchart TD
    A[Coordinator, LLM] --> B[Cluster specialist, LLM]
    B --> C[Logs specialist, LLM]
    C --> D[Knowledge search, code]
    D --> E[Diagnoser, LLM]
    E -->|one missing fact| B
    E -->|one missing fact| C
    E -->|submit| F{Verifier, code}
    F -->|refused| E
    F -->|accepted| G[Root cause with proof]
    E -->|not sure| H[Human]
```

**LangGraph** is the process chart in code (`rootsage/team.py`):

| Word | Meaning | In our code |
|---|---|---|
| State | The patient file that everybody reads and adds to | `class State` |
| Node | One worker. Takes the state, returns what it changed | `coordinator`, `diagnoser`, ... |
| Edge | "Then go to..." | `add_edge` |
| Conditional edge | "If refused go back, otherwise finish" | `add_conditional_edges` |

Design choices:

- **Quotes are checked between agents.** A specialist's finding reaches the others only if its quote really exists. One agent cannot pass an invented fact to the next.
- **Each specialist has only its own tools**, so it stays on its job.
- **Knowledge search uses no LLM.** It searches with the errors found in the logs. In Level 2, case 81 failed because the agent searched with a probe message. This also saves requests.
- **Specialists work one after another.** On a free API with a pause between requests, running them in parallel saves no time, and a fixed order keeps evidence ids stable.
- **The final gate is shared** with the single agent (`Gate` in `agent.py`), so the comparison is fair.
- **Everything has a limit**: 4 turns per specialist, 7 for the diagnoser, 2 questions, 3 refusals.

## Step 3: is the team worth it?

Model `gemini-3.5-flash-lite`, one run each, 31 December 2026. Both use the same tools, search and final gate.

| Same 24 dev cases, runbooks, vector search | Correct | Confidently wrong | Escalated | API requests |
|---|---:|---:|---:|---:|
| Single agent | 22 (91.7%) | 1 (4.2%) | 1 (4.2%) | 165 |
| Agent team (LangGraph) | 22 (91.7%) | 0 (0.0%) | 2 (8.3%) | 312 |

- **Same accuracy, 1.9 times the requests.** The team is not better at finding the cause.
- **The team failed more safely**: 0 confident mistakes against 1. That is a difference of one case, so it is a hint and not proof.
- **They failed on different cases.** The single agent missed `trainticket/runtime/9` and `30`, the team `trainticket/runtime/11` and `boutique/runtime/41`.
- **Runs vary.** The single agent scored 23 of 24 a day earlier with keyword search and an older quote check. One case more or less is within normal variation.

Conclusion: the single agent stays the default. The team is an option when a wrong answer costs more than extra requests.

## Questions an interviewer may ask

1. **What is MCP?** An open protocol that lets AI apps discover and call tools in a standard way.
2. **How is it different from function calling?** Function calling is how a model asks for a tool. MCP is how an app finds and reaches tools that live in another program. They work together.
3. **Why not call the Python functions directly?** Inside one program that is simpler, and our own agent does it. MCP pays off when other apps or languages need the same tools.
4. **What is stdio transport?** The client starts the server and they exchange messages through standard input and output. The server must not print anything else there, because it would break the messages.
5. **What are the security risks?** A tool can do harm, and its output can contain hidden instructions. Our tools are read-only, and the agent treats tool output as data, not as commands.
6. **Why LangGraph and not a plain loop?** The single agent is a plain loop, and that is fine. With several workers, going back and stopping rules, a graph keeps the flow visible and testable.
7. **When is multi-agent worth it?** When jobs need different tools or instructions, or when one context gets too long. It costs more requests and adds places to fail, so it must be measured against a single agent.
8. **What is the main risk between agents?** A mistake by one is believed by the next. We check every quote in code before it is passed on.
9. **How do you stop endless loops?** Fixed limits on turns, questions and refusals. When they run out, the incident goes to a human.
10. **Did multi-agent help?** On 24 development cases it had the same accuracy (22) with 1.9 times the requests. It made no confident mistake, the single agent made one. I kept the single agent as the default.
