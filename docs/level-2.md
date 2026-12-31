# Level 2: RAG over runbooks and past incidents

## The idea

RAG means Retrieval-Augmented Generation: **search first, then answer**.

A new doctor in an open-book exam does not memorise every disease. They see the symptoms, open the right page, then examine *this* patient before deciding. RootSage does the same:

| Exam | RootSage |
|---|---|
| Patient | The incident: pods, events, logs |
| Medical book | Runbooks: "this symptom usually means..." |
| Old patient files | Past incidents |
| Finding the right page | Retriever |
| Doctor | LLM agent |
| Test report that proves the disease | Evidence E1, E2, checked by the verifier |

A page of the book never proves that this patient has the disease. So search results get ids K1, K2 and the verifier refuses them as proof. **Knowledge suggests. Evidence proves.**

## Read the files in this order

| File | What it does | Why it exists |
|---|---|---|
| `knowledge/runbooks/` | Six runbooks written from official docs | The benchmark has runbooks for only 6 of our 12 root causes |
| `knowledge/split.json` | Freezes memory, dev and test cases | You cannot trust a score on cases you tuned on |
| `rootsage/signals.py` | Reduces an incident to its abnormal lines | Writes past incidents, and builds queries for scoring |
| `rootsage/knowledge.py` | Loads all documents | One place decides what the agent may look up |
| `rootsage/retriever.py` | Keyword, vector and hybrid search | The "R" in RAG |
| `rootsage/agent.py` | New tool `search_knowledge` | The agent decides when to search (agentic RAG) |
| `rootsage/verifier.py` | Refuses K ids as proof | Stops the agent from quoting a runbook as evidence |

## Words you need

- **Embedding**: a list of numbers that stands for the meaning of a text. Texts with similar meaning get similar numbers.
- **Cosine similarity**: how closely two embeddings point in the same direction. 1 means the same direction.
- **BM25**: keyword search that rewards rare shared words. Strong on exact error messages.
- **Hybrid search**: BM25 and embeddings together.
- **Reciprocal Rank Fusion (RRF)**: merges two rankings by position, because their scores use different scales.
- **Chunk**: the piece of text that is stored and found. Our runbooks are about one page, so one runbook is one chunk.
- **hit@3**: how often a correct document is in the first three results.
- **MRR**: average of 1/position of the first correct document. 1.0 means always first.
- **Data leakage**: the answer reaches the system by accident, so the score is too good.

## Measured: search quality

Keyword search, no LLM. The query is built by code from the incident's abnormal lines. "Correct" means that the document is about the true root cause.

| Knowledge | Split | Cases | hit@1 | hit@3 | MRR |
|---|---|---:|---:|---:|---:|
| Runbooks | dev | 24 | 58.3% | 83.3% | 0.69 |
| Runbooks | test | 93 | 84.9% | 91.4% | 0.88 |
| Runbooks + past incidents | dev | 24 | 83.3% | 100.0% | 0.90 |
| Runbooks + past incidents | test | 93 | 90.3% | 97.8% | 0.93 |

**Keyword, vector or hybrid?** Measured on the 24 dev cases with `gemini-embedding-001`:

| Knowledge | Method | hit@1 | hit@3 | MRR |
|---|---|---:|---:|---:|
| Runbooks | keyword | 58.3% | 83.3% | 0.69 |
| Runbooks | **vector** | **83.3%** | **91.7%** | **0.88** |
| Runbooks | hybrid | 75.0% | 87.5% | 0.81 |
| Runbooks + past incidents | keyword | 83.3% | 100.0% | 0.90 |
| Runbooks + past incidents | **vector** | **95.8%** | **100.0%** | **0.98** |
| Runbooks + past incidents | hybrid | 91.7% | 100.0% | 0.96 |

Vector search is therefore the default when an embedding model is set. Hybrid is often recommended, but here both rankings count equally, so the weaker keyword ranking pulls the better one down. On 24 cases, vector and hybrid differ by only two first places, so this is a choice, not a law.

The choice was then checked once on the 93 held-out cases, with no change to the search afterwards:

| Knowledge | Method | hit@1 | hit@3 | MRR |
|---|---|---:|---:|---:|
| Runbooks | keyword | 84.9% | 91.4% | 0.88 |
| Runbooks | **vector** | 88.2% | **97.8%** | **0.93** |
| Runbooks | hybrid | **90.3%** | 95.7% | 0.92 |
| Runbooks + past incidents | keyword | 90.3% | 97.8% | 0.93 |
| Runbooks + past incidents | **vector** | **95.7%** | 97.8% | **0.97** |
| Runbooks + past incidents | hybrid | 92.5% | 97.8% | 0.95 |

With runbooks only, hybrid puts the right one first slightly more often (84 against 82 cases), while vector has it in the first three more often (91 against 89). The agent reads the first three, so vector stays the default.

How to read this honestly:

- **Do not use the "past incidents" rows as a headline.** In 80 of the 93 test cases the abnormal lines use exactly the same words as a remembered incident, because the benchmark injects the same fault into many services. Real incidents repeat less.
- **Test is easier than dev.** Dev has two cases per root cause. Test keeps the benchmark's mix, where 65 of 93 cases are four types that quote a clear message: wrong password, wrong port, zero replicas and sidecar conflict.
- **Weak spot:** with runbooks only, no liveness case (0 of 9 in test) is ranked first. Liveness and readiness runbooks share almost all words.
- Six of the runbooks were written for this project, after seeing memory cases and dev cases 81 and 84, never test cases.
- This scores the search, not the diagnosis. The next section scores the diagnosis.

## Measured: the agent with and without RAG

Model `gemini-3.5-flash-lite`, keyword search, one run per setting, 30 December 2026.

| Same 24 dev cases | Correct | Confidently wrong | Escalated | API requests |
|---|---:|---:|---:|---:|
| Rules | 11 (45.8%) | 1 (4.2%) | 12 (50.0%) | 0 |
| LLM agent | 21 (87.5%) | 3 (12.5%) | 0 (0.0%) | 141 |
| LLM agent + runbooks (RAG) | 23 (95.8%) | 0 (0.0%) | 1 (4.2%) | 150 |

What the runs taught us:

- **RAG helped with shared-database faults.** Without runbooks the agent often blamed a service that only suffered from the fault. All 3 confident mistakes were of this kind. The other fault types were solved with and without RAG.
- **The verifier caused a wrong answer.** The agent named the database correctly, was refused for weak proof, and switched to a victim whose proof passed. It may no longer change the blame without new evidence.
- **That guard is not complete.** Any new evidence unlocks a change, even if it is unrelated. The Level 4 challenger should close this gap.
- **The same case can get different answers.** `trainticket/runtime/81` was solved in one run and failed in another with the same settings, so one run proves little.
- **First 12 cases:** used to design the guards (10 correct without RAG, 12 with). **Last 12:** run afterwards with no code change (11 and 11).

## Questions an interviewer may ask

1. **What is RAG and why use it here?** The model searches trusted documents before it answers. Our runbooks can be updated in a text file, with no retraining, and we can see which document was used.
2. **RAG or fine-tuning?** RAG for facts that change or must be traceable. Fine-tuning for style or behaviour. Runbooks change, so RAG.
3. **Keyword, vector or hybrid?** I built all three and measured them. Vector won on the dev split, so it is the default. In general, keywords win on exact text such as "Error 1290". Embeddings win when the words differ: "cannot log in" shares no useful word with "Access denied". Keyword search really fails on that query in this project, while hybrid search puts the right runbook first.
4. **Why RRF and not adding the scores?** BM25 has no upper limit and cosine stays within -1 to 1. Positions are comparable, raw scores are not.
5. **Why no vector database?** There are 70 documents. Comparing with all of them is exact and takes milliseconds. A vector database helps with approximate search over very large collections.
6. **How did you choose the chunk size?** Each runbook covers one fault in about a page. Splitting it would separate the symptom from the advice.
7. **Can RAG make the agent worse?** Yes, a wrong hint can mislead it. So hints are not proof, and evaluation compares RAG off, runbooks, and all.
8. **How did you prevent leakage?** Memory, dev and test do not overlap, a case cannot find itself, service names are removed, and tests check this. One of those tests caught a service name hidden in a URL.
9. **Your score rises with past incidents. Is that real?** Partly. 80 of 93 test cases repeat the wording of a remembered one, so I report runbooks only as the main number.
10. **How do you evaluate RAG?** In two parts: retrieval (hit@k, MRR) and the final answer (correct, confidently wrong, escalated). Otherwise you cannot tell which part failed.
11. **Did RAG really help?** On 24 dev cases, confident mistakes fell from 3 to 0 and correct answers rose from 21 to 23. The gain comes from one fault family, shared-database faults. The sample is small, so I call it promising, not proven.
12. **Tell me about a bug you found by measuring.** My verifier pushed the agent from a right answer to a wrong one, because the wrong one was easier to prove. I found it in the saved refusals and added a rule against changing the blame without new evidence.
