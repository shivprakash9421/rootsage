# Level 4: the challenger

Status: the first design (`ask`) was measured and did not help. The second (`blind`) catches far more in a direct test. Its effect on full investigations is not measured yet.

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
- **A blind reviewer.** It gets the same evidence but is not told the claim. Plain code compares the two diagnoses. See below for why.
- **It may investigate.** It has the read-only tools for one service and can look at logs that nobody opened.
- **Runbooks are searched with the quoted errors** when RAG is on, not with the claimed cause, so the claim is not given away.
- **At most two objections.** If they still disagree, a human decides.
- **It works for both engines**, because it is part of the shared `Gate`.

## What failed first: the yes-man

The first version (`--challenge ask`) showed the reviewer the claim and asked for an objection. Measured with `gemini-3.5-flash-lite` on the 24 dev cases, 1 January 2027:

| | Correct | Confidently wrong | API requests |
|---|---:|---:|---:|
| No challenger | 23 | 1 | 155 |
| Challenger, `ask` | 22 | 2 | 176 |

It made **0 objections in 24 reviews**, and opened a tool in only one of them. Both wrong answers passed. The likely cause is **anchoring**: whoever has read an answer tends to agree with it. The direct test below shows that this is not true for every mistake. (The difference of one correct case is run-to-run variation, since it never changed an answer.)

The fix copies a real practice. A second radiologist reads the X-ray before hearing the first opinion. So `--challenge blind` hides the claim, and agreement means that two separate readings reached the same result.

## Testing the alarm, not the whole house

A full evaluation rarely shows the challenger a wrong answer, because the agent is mostly right. So `eval-challenger` tests it directly. Each incident gives two claims about the same evidence: the true one, and a wrong one that an agent could plausibly make (a victim, or a cause that is easily confused).

- **Caught**: objects to the wrong claim. Higher is better.
- **False alarm**: objects to the true claim. Lower is better.

A challenger that always agrees has 0% of both. One that always objects has 100% of both. Both are useless.

```bash
python -m rootsage eval-challenger --style ask
python -m rootsage eval-challenger --style blind
```

### Result

`gemini-3.5-flash-lite`, 24 dev cases, 2 January 2027:

| Style | Wrong claims caught | False alarms | API requests |
|---|---:|---:|---:|
| `ask` | 18 of 24 (75.0%) | 0 of 24 (0.0%) | 52 |
| `blind` | **24 of 24 (100.0%)** | 2 of 24 (8.3%) | 53 |

- **`ask` is not a yes-man in general.** It caught most confused causes. It missed all 4 claims that blame a victim of a broken database, which is the mistake our agent really makes. That is why it did nothing in the full run.
- **`blind` caught all of them** and named the true diagnosis in 22 of 24.
- **Both false alarms were services scaled to zero.** The `0/0` row stood in the evidence and was overlooked. Since then, code lists services without pods for the reviewer. That fix was made after seeing these cases.
- **We did not list recently restarted pods.** The benchmark restarts what it breaks, so on the dev cases that list named the faulty service every time. It would have raised the score without making the reviewer better.
- A false alarm is not a wrong answer yet: the investigator can defend its diagnosis.
- The wrong claims were written by us. Real mistakes may be harder to spot.

## Limits

- It uses the same model as the investigator, so both can share a blind spot.
- It cannot help when the investigator gives no answer at all (`trainticket/runtime/30`).
- It can object wrongly and turn a correct answer into an escalation. The comparison must count that.

## Questions an interviewer may ask

1. **What is new in your project?** Two checks after the diagnosis: code proves that the evidence is real, then a challenger tries to disprove the conclusion, and its objections must pass the same evidence check.
2. **Is this just "ask the model to check itself"?** We tried that first, and it agreed 24 times out of 24. Now the reviewer does not know the answer, may collect new evidence, and is ignored when it cannot quote proof.
3. **What if the challenger is wrong?** The investigator can defend the diagnosis with stronger proof. After two proven objections the case goes to a human.
4. **How do you measure it?** Compare the same cases with it on and off: how many confident mistakes it removes, and how many correct answers it damages.
5. **What does it cost?** At least one more request for each diagnosis.
6. **Tell me about something that did not work.** My first challenger approved every diagnosis, including both wrong ones. I built a separate test with true and wrong claims. It showed that the reviewer missed exactly one family: a victim blamed instead of the database. A blind second opinion caught 24 of 24 wrong claims, against 18 for the first design, at the price of 2 false alarms.
