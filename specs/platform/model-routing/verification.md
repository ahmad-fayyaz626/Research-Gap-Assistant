# M2 verification

## Offline regression

From the repository root with `PYTHONPATH=src`, the corrected `python -m unittest discover -s tests -v` run finished in 898.167 seconds. Of 683 tests, 679 passed and four optional model tests skipped. The earlier run loaded a mock configured for a single dispatch and timed out before its second response. A two-request mock burst now exercises identity mismatch directly. The full runs overlapped, so their durations are unsuitable for comparing model speed.

## Matched live diagnostic, 2026-12-12

The local OmniRoute gateway reported the requested model on eight requests. Each route saw the same four inputs. Times are seconds measured around individual calls on this machine. Tokens include input and output.

| Operation | Luna seconds | Sol seconds | Luna tokens | Sol tokens |
| --- | ---: | ---: | ---: | ---: |
| Discovery plan | 6.16 | 5.48 | 528 | 478 |
| Screen one synthetic abstract | 7.09 | 6.57 | 837 | 679 |
| Assess the idea | 8.48 | 9.32 | 1,098 | 1,086 |
| Reassess with a counterexample | 3.31 | 5.65 | 866 | 964 |
| **Sum** | **25.04** | **27.02** | **3,329** | **3,207** |

Both routes generated two queries, extracted a 30% reduction with the correct sentence, proposed a gap and returned a rejection citing E2 after the second study appeared. These are structured model replies. The experiment supplied the counterexample directly. A full literature search, independent adjudication and end-to-end speed comparison remain open. One sample per operation cannot establish a faster or more accurate model. The gateway reported usage but this test could not independently verify billing.

### Inputs and procedure

1. Use the question “Can adaptive retrieval reduce hallucinations in retrieval-augmented question answering while using fewer retrieval calls than fixed retrieval?” with the initial English planning context, empty history and no date limits. Call the OmniRoute planner once per route.
2. Screen the synthetic abstract “We compared adaptive retrieval with fixed retrieval on 200 questions. Adaptive retrieval reduced calls by 30% versus fixed retrieval. Hallucinations were not measured.” Use the numbered sentence payload, the configured extraction adapter and the normal sentence interpreter.
3. With a temporary SQLite job per model, use the Engine 4 decision reasoner on the question “Can adaptive retrieval reduce hallucinations and retrieval calls compared with fixed retrieval in question answering?” Give it the last two sentences as abstract evidence E1.
4. Hold the proposed gap fixed across models. The examined studies lack a joint evaluation of hallucinations and retrieval calls for adaptive versus fixed retrieval. Add synthetic abstract E2, “On 200 questions, adaptive retrieval reduced hallucinations from 12% to 8% and mean calls from 4 to 2 compared with fixed retrieval.” Use Engine 5's reassessment instruction, payload and schema through the shared structured call with one attempt. The first two tasks ran Luna then Sol. The final two ran Sol then Luna.

## Configuration and replay

Set `RG_REASONING_MODEL=chatgpt/gpt-6.1-sol` in the local ignored environment file or in each process environment. Use `chatgpt/gpt-6-luna` for the Luna comparison. Restart the worker after changing the file. Keep one route for the entire job, including retries. Use a separate database for each comparison. Removing the setting restores the existing discovery list and downstream model settings. The override does not select an account or configure gateway billing.

The three live configuration loaders resolved Sol on the local checkout. Engine 3 comparison uses the same deterministic code with either model. A single-route discovery configuration can still use the existing keyword fallback if planning fails. Check the recorded plan when comparing runs.
