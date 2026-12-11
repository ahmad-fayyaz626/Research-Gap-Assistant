# Decision-first fast path — implementation plan

**Status:** Approved 2026-12-11. Requirements are in [spec.md](spec.md).

## Order of work

Each phase is tested and recorded in [verification.md](verification.md) before the next one starts. A phase is committed only when the owner asks.

| Phase | Scope | Main files |
| --- | --- | --- |
| 0 | Live measurement of concurrency and reply format | Scratch probe only; results in [spec.md](spec.md#measured-basis-phase-0-2026-12-11) |
| 1 | Documents | `ARCHITECTURE.md`, `ROADMAP.md`, this folder, amendments in specs 002–004 |
| 2 | Engine 2 | `understanding/preliminary.py`, `understanding/strategy_model.py`, `acquisition/service.py`, `understanding/field_profiles.py` |
| 3 | Engine 3 | `comparison/contracts.py`, `matrix.py`, `graph.py`, `gaps.py`, `invariants.py`, `engine.py`, frozen datasets `-v2`, `comparison_evaluation.py` |
| 4 | Engine 4 | new `src/research_gap/gaps/` |
| 5 | Runner and live acceptance | new `src/research_gap/gaps/runner.py` and `__main__.py`, `verification.md` |

## Engine 2

- **Sentence splitter.** `abstract_sentences(text)` returns `(start, end)` pairs. It breaks after `.`, `!` or `?` followed by whitespace and an uppercase letter, digit, bracket or quote. Offsets index the stored discovery abstract, so `resolve_abstract_span` needs no change.
- **`screening_v3`.** New reply contracts cite sentence IDs. Interpretation produces the existing `PreliminaryPaper` and `AbstractSpan`, so the handoff and Engine 3 adapter read v3 results without change. The loader also reads `screening_v3`. A job that already holds a `screening` or `screening_v2` run keeps replaying it.
- **Ranked subset.** `run_preliminary_profiles(..., limit=12)` screens the top `limit` studies by `rank`. `PreliminaryRun.unscreened_study_ids` lists the others; the default is empty, so older saved runs still validate.
- **Concurrency.** `OmniRouteExtraction` gets a `burst` attribute (default 1) and a lock around pacing. With `burst > 1` the spacing rule allows up to `burst` dispatches together. The 62-second window of six dispatches is unchanged. Screening sends its batches from a thread pool of size `burst`. `StrategySettings` is not changed, so existing configuration keys and replays are unaffected.
- **Screening timeout.** A screening call may wait `max(settings.timeout, 90)` seconds, because a five-abstract reply took up to 34 s in Phase 0.
- **Decisive acquisition.** `AcquisitionService.run(..., full_text_studies=None, full_text_target=None)` keeps today's behaviour when both are `None`. Otherwise it tries PDFs only for the listed studies, in order, until `full_text_target` full-text documents are committed. Other studies are committed from their scored abstract with `failure_reason="full_text_not_requested"`.

## Engine 3

- New cell status `abstract_stated`, produced from a resolved screening observation of the scored version when no verified claim exists for the field. The cell carries the observation value, its abstract evidence ID and `evidence_tier="abstract"`.
- Claim nodes for abstract observations, with an edge of the field's type marked `tier="abstract"`. Abstract edges are excluded from labels, entity edges, support counts and conflict detection.
- Gap checks: a field whose best evidence is `abstract_stated` gives at most `tentative`.
- New invariant: no abstract-tier edge or cell contributes to an established gap, a support count or a conflict.
- Rule revisions are bumped, which changes `config_digest`. Frozen datasets get `-v2` copies with re-derived expected outputs; `-v1` files are left untouched.

## Engine 4 (`src/research_gap/gaps/`)

| File | Contents |
| --- | --- |
| `contracts.py` | Strict reasoner reply (`DecisionReply`), `EvidenceRef`, `DecisionBrief`, `VerificationCheck`, `Counterexample`, `Candidate`, `DecisionResult` (its validator enforces verdict consistency) |
| `brief.py` | Deterministic compact view of the screened studies in a snapshot. Each verified claim or abstract statement gets an alias `E1`, `E2`, … with its field, tier, value and quote; unknown fields are listed by name only |
| `reasoner.py` | One structured Luna call through the Engine 2 adapter, reserved and settled in the same SQLite ledger (strategy `decision`); bounded retry on invalid output; replays a settled reply |
| `validator.py` | Aliases exist and belong to the cited study; the counterexample matches all three facets; candidates carry no universal-absence wording; `author_reported` needs a cited limitation; checks only on cited studies; at most 3 candidates |
| `decide.py` | Targeted checks on each study's acquired parsed full text (shared cap of 6 calls, at least 2 per request, never into the 8 calls reserved for gaps), snapshot rebuild, deterministic verdict and tiers, and the committed result keyed by idea and snapshot (stored in `engine2_strategy_plans`; no new table) |
| `runner.py`, `__main__.py` | The fast-path stages with progress output |

The final verdict and tiers are computed deterministically from the validated reasoner output and the rebuilt snapshot.
