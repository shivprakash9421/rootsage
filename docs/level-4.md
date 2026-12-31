# Level 4: the challenger

Status: built and tested with scripted answers. The effect on real diagnoses is not measured yet.

## The idea

In a court, evidence can be real and the wrong person can still be accused. So there is a defence lawyer who asks: "Does this evidence really prove it was him?"

| Court | RootSage |
|---|---|
| Police | Investigator (single agent or team) |
| Is the evidence genuine? | Verifier, plain code |
| Defence lawyer | **Challenger**, a second LLM call with a fresh view |
| No agreement | A human decides |

```mermaid
flowchart TD
    A[Investigator] -->|diagnosis| B{Verifier: is the proof real?}
    B -->|no| A
    B -->|yes| C{Challenger: does it prove this cause?}
    C -->|objection with real proof| A
    C -->|no objection| D[Root cause with proof]
    C -->|second objection| E[Human]
```

## Why we need it

Real failures from our own runs:

- `trainticket/runtime/9`: the log line about a read-only database was real, but the agent blamed the service that reported it. A witness was accused.
- `trainticket/runtime/81`: "Readiness probe failed" was real, but only a side effect.

The verifier passes both, because the quotes are genuine.

## Design choices

- **The same rule for both sides.** An objection counts only if it quotes real evidence. Otherwise a nervous reviewer could block good answers.
- **A fresh view.** The challenger sees the claim, its proof and the raw evidence. It does not see the explanation, because a convincing story can mislead a reviewer too.
- **It may investigate.** It has the read-only tools for one service and can look at logs that nobody opened.
- **The runbook of the claimed cause is shown to it** when RAG is on, for example "blame the database, not the service that returned HTTP 500".
- **At most two objections.** If they still disagree, a human decides.
- **It works for both engines**, because it is part of the shared `Gate`.

## Limits

- It uses the same model as the investigator, so both can share a blind spot.
- It cannot help when the investigator gives no answer at all (`trainticket/runtime/30`).
- It can object wrongly and turn a correct answer into an escalation. The comparison must count that.

## Questions an interviewer may ask

1. **What is new in your project?** Two checks after the diagnosis: code proves that the evidence is real, then a challenger tries to disprove the conclusion, and its objections must pass the same evidence check.
2. **Is this just "ask the model to check itself"?** No. The reviewer does not see the original reasoning, may collect new evidence, and is ignored when it cannot quote proof.
3. **What if the challenger is wrong?** The investigator can defend the diagnosis with stronger proof. After two proven objections the case goes to a human.
4. **How do you measure it?** Compare the same cases with it on and off: how many confident mistakes it removes, and how many correct answers it damages.
5. **What does it cost?** At least one more request for each diagnosis.
