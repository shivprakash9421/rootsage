# Level 1: what to understand

Read the files in this order. Each one is short.

| File | What it does | Why it exists in real work |
|---|---|---|
| `case.py` | Loads an incident and keeps the answer separate | If the agent can see the answer, the score means nothing (data leakage) |
| `tools.py` | Read-only checks such as `describe_pod` | An agent should inspect production, never change it |
| `rules.py` | Simple if-else diagnosis | A baseline shows whether the LLM is worth its cost |
| `verifier.py` | Checks each quote against raw output | LLMs invent evidence; code catches it |
| `agent.py` | LLM loop: think, call a tool, read, repeat | This pattern is called ReAct |
| `evaluate.py` | Counts correct, wrong and escalated | In an outage, a wrong answer costs more than no answer |

## Words you need

- **Pod**: one running copy of a service.
- **Liveness probe**: Kubernetes asks "are you alive?" If not, it restarts the container.
- **Readiness probe**: Kubernetes asks "can you take traffic?" If not, it stops sending users there.
- **OOM-killed**: the container used more memory than its limit, so it was killed.
- **Sidecar**: a helper container running next to the application in the same pod.

## Do these three cases by hand

Read the raw output, decide the cause yourself, then run the tool.

1. `boutique/runtime/9`: compare the probe port with the container port.
2. `boutique/runtime/26`: find the memory message in the events.
3. `trainticket/runtime/81`: RootSage gets this wrong. The probe failure is real, but it is a symptom.

## Questions an interviewer may ask

1. **Why not trust the LLM's explanation?** It can sound right and quote logs that do not exist. The verifier re-checks every quote in code.
2. **Why is the verifier not another LLM?** Checking that text exists is an exact task. Code is free, fast and gives the same answer each time.
3. **Your rules scored 95.6%. Why add an LLM?** That was on the system the rules were written for. On an unseen system they scored 0%.
4. **What does the verifier miss?** Real evidence with a wrong conclusion, as in case 81. A challenger agent is planned for that.
5. **Why count confidently wrong answers separately?** Accuracy treats "wrong" and "not sure" the same. An on-call engineer does not.
