# Topic history registry

This directory stores the durable source-topic ledgers used by the content pipeline.

- `history.json`: sources whose Korean article passed quality review.
- `attempt_history.json`: every source selected for a writing attempt, including failed drafts, review failures, and English-translation failures.

These files contain source URLs, titles, timestamps, and pipeline states. They do not contain prompts, API credentials, or article bodies.

**Do not delete or reset these files as routine cleanup.** Candidate deduplication reads both ledgers. A source recorded in the attempt ledger is intentionally blocked from automatic selection even when its previous attempt failed; review the corresponding local draft and status report before clearing an entry.

The pipeline migrates existing `output_files/history.json` and `output_files/attempt_history.json` into this directory on the next history write. The migration preserves the existing records. Commit and push changes to these JSON files to share the same deduplication history across machines. The pipeline does not automatically commit this repository's registry.
