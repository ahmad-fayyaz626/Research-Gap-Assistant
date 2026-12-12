# M3 verification — 2026-12-12

- 52 focused tests passed using python -m unittest test_decision_first_engine2 test_decision_first_engine4 test_acquisition test_rag test_performance with src and tests on PYTHONPATH. Includes ordered overlap, worker exclusion, exception recovery and replay.
- Rebuilt an empty index from a private copy of sample-gap-20261212-205115 using the local pinned encoder and four CPU threads. All 25 documents indexed in 115.75 seconds after warm-up. All 939 SQLite passage payloads and Chroma IDs matched. Five sampled vectors retrieved their own IDs in the top five.
- Replayed the gaps CLI through compare with HTTPX sends blocked. Same pinned snapshot, 25 rows. Replay still paid 18.4 seconds waiting for model startup and index checks.
- The original live acquisition took 47.21 seconds and indexing took 123.01 seconds. Saved papers bypass network and parsing. No live speedup or new gap verdict measured. Other tests ran during the rebuild. The full suite was not rerun.
