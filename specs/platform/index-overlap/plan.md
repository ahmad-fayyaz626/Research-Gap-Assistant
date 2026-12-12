# Plan

Use one ordered background consumer inside the acquisition worker lock for the gaps CLI. Join warm-up before the first embedding. Drain before releasing the lock, including on exceptions. Leave standalone acquisition and controlled runs unchanged. Report only the remaining wait as index time so overlapping work counts once.

## Operating the CLI

Run the usual python -m research_gap.gaps command. Use --sequential-index for the old scheduling behavior. For a fair comparison, use separate copies of the same completed discovery job before acquisition, each with its own empty vector directory. Compare combined acquire + index seconds, document coverage, and passage IDs. Keep hosted demos separate from evaluation.

The index_wait message marks the end of acquisition and the start of waiting for pending local work. The acquire and index summaries follow when the queue drains. Index seconds measure remaining wait, including any model startup still in progress. A failed index status follows the existing coverage policy. An unexpected worker exception stops comparison and releases the lock after pending tasks finish.
