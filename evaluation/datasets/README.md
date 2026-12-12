# Frozen research examples

[edge-latency-v1.json](edge-latency-v1.json) is a synthetic example for testing handoffs. It contains invented studies and labels. It is suitable for contract checks and reviewer practice, not for measuring real research quality.

Reviewers can label each passage independently before looking at the expected labels in the fixture.

| Label | How to apply it |
| --- | --- |
| Supports | The passage directly supports the scoped claim or part of its rationale. Say which. |
| Conflicts | The passage reports a finding that contradicts the claim under comparable conditions. |
| Insufficient | The passage is missing, unclear, or covers a different setup. |
| Unreported | The specific field is absent from the material examined. Record what you examined. |
| Explicit negative | The passage expressly says the event did not happen or the measure was not reported. Keep the exact citation. |

Check identity, version, location, and whether the text actually supports the statement. For example, a passage saying one study omitted latency supports a limitation of that study. It does not establish that other studies never measured latency. If two reviewers disagree, record both labels and agree on a reason before freezing new evaluation data. Keep new editions under a new fixture ID.

## Engine 3 comparison datasets (frozen 2026-12-11)

These datasets are specified in the [Engine 3 final plan](../../specs/003-research-comparison/final_plan.md#8-frozen-evaluation-datasets) and were frozen on 2026-12-11. The review, decisions R1–R15, the reviewer record and the SHA-256 hashes are in [dataset-review.md](../../specs/003-research-comparison/dataset-review.md). Their expected outputs are hand-written and reviewed, then frozen in task RC-T01b **before** the code that produces them. Every record carries an `origin` of `edge-latency-v1`, `engine3_synthetic` or `engine2_contract_shaped_synthetic`. Change a frozen dataset only by publishing it under a new ID.

| Dataset | Derived from | Contents | Used for |
| --- | --- | --- | --- |
| `edge-latency-comparison-v1.json` | `edge-latency-v1` (by SHA-256; v1 stays unchanged) | v1's studies, versions, documents, passages and corpora; Engine 3 claim records with clause evidence; expected matrix, edges, counts and conflicts for `starting-v1` and `expanded-v2` | RC-01 to RC-07 acceptance |
| `engine3-normalization-labels-v1.json` | — | 77 labeled label pairs: 32 equivalent and 45 hard negatives (for example ResNet-50/101, CIFAR-10/100, top-1/top-5, −20 °C/20 °C) | Normalization merge precision and recall |
| `engine3-scenarios-v1.json` | — | 23 multi-study scenarios with full expected outputs (version mismatch, gate failures, unknown states, conflict kinds, gap checks), plus 9 gap-aggregation cases | Golden and component accuracy |

Two choices in `edge-latency-comparison-v1` are synthetic and must stay labeled as such: analyzing both versions of `benchmark` (real Engine 2 analyzes one version per study per job), and the `latency` metric label on `counterexample` (recall for "median inference latency" phrasing is measured separately in the scenarios set).

## Engine 5 critic dataset (frozen 2026-12-12)

[engine5-critic-v1.json](engine5-critic-v1.json) is the offline acceptance dataset for Engine 5, evidence verification ([EV-T02](../../specs/005-evidence-verification/tasks/EV-T02-dataset/task.md)). It is synthetic. Studies, authors, DOIs (prefix `10.5555/`), arXiv IDs (`2999.`) and PDF links (`example.invalid`) are invented.

- **Starting job:** six studies, A to F. Four have full text with verified limitation claims. Two are abstract-only with screened limitation statements. There are five candidate gaps, G1 to G5. `tests/verification/fixtures.py` seeds them into a real job database through the Engine 2 write paths, builds the Engine 3 snapshot, and stores the fast-path results where the fast path stores them.
- **Search pool:** six new studies (N1 to N6), one title-only look-alike (X), three other-provider copies of starting studies, and 30 filler studies (`BULK`). It also holds frozen provider pages keyed by query terms and one scripted full-text check (N1).
- **Scenarios S1 to S7:** each has a scripted critic and expected results. They cover all four outcomes, refinement and late refinement, a cross-candidate flip, early stopping, study identity, the 10-per-round and 45-in-total caps, a full provider outage and invalid critic replies. Expected results were written from rules EV-G and EV-H before any Engine 5 logic existed.
- **Review:** an AI self-review by the authoring agent against EV-G and EV-H, recorded in the EV-T02 evaluation. It is not an independent human review.
- **Freeze:** the SHA-256 with CRLF normalized to LF is `8ceb721d787b9a77624836c8e9e5efd22a80e013410b90898ea0ca629d2bcd0b`. `tests/verification/test_dataset.py` checks it. Any change needs a new ID (`engine5-critic-v2`).

## Engine 5 adjudication dataset v2 (frozen 2026-12-12)

[engine5-adjudication-v2.json](engine5-adjudication-v2.json) is the development and regression set for the Engine 5 adjudicator ([EV-T13](../../specs/005-evidence-verification/tasks/EV-T13-gap-validity/task.md)). It is not a held-out set, and results on it are not unbiased production accuracy. It does not replace [engine5-adjudication-v1.json](engine5-adjudication-v1.json), which is unchanged.

- **Historical items (33):**
  - 17 from EV-T12 live set 1 (`.local/live-ev12-*`), 15 from set 2 (`.local/live-ev12v2-*`), and the EV-T11 probe item from v1.
  - Each holds exactly what the adjudicator received: the claim, the question and the numbered quotes with their study, field, tier, location and truncation flag.
  - `audit.dataset_items` rebuilt every item from the stored ledger and checked the rebuilt quote list against the recorded one.
  - The tags include all 4 reported-finding false accepts, the 9 legitimate final retains, 5 unsupported rejects and 5 absence claims.
- **Model output vs manual labels:**
  - `model_generated` holds the recorded model replies: the in-run reply, the EV-T12 v2 re-adjudication and the probe reply.
  - `manual` holds the labels: decision supported, gap form, stated absence and the expected EV-T13 decision.
  - The AI reviewer (Claude) assigned these labels on 2026-12-12. The owner has not reviewed them.
- **Constructed fixtures (15):** deterministic cases kept apart from the historical items, under `constructed`. They cover the conflict, reported-finding and missing-evaluation verdicts, consistency and evidence identity, the label rule, and a legacy record.
- **Content:**
  - Quotes are excerpts from open-access abstracts and full texts on public topics, at most 1,500 characters each, the same as the adjudicator receives.
  - There are no credentials, no private inputs and no raw databases.
- **Freeze:**
  - The SHA-256 with CRLF normalized to LF is `5f2fe1d6ecda5858bf1d9f007d6742877a7f614fb8d6ab0727211d4ad5288d6b`.
  - `tests/verification/test_gap_validity.py` checks it.
  - Any change needs a new ID (`engine5-adjudication-v3`).
