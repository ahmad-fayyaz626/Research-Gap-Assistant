# Milestone 2 — Plan

The FastAPI process accepts and reads jobs. SQLite stores the session, job status, and checkpoints. The worker is a separate command from the same Python package. It reads queued work and runs two deterministic fixture steps.

Use one SQLite transaction to create the session and job. Each step commits its output and updated checkpoint together. Derive study counts from unique study IDs in a committed output. Keep the result unchanged on restart by running only steps after the last checkpoint.

Use a separate local SQLite lock file to admit one worker per job database. Holding its write lock does not block API access to the main database. The operating system releases the lock when the worker exits. This local lock assumes the API and workers use the same resolved database path on the same machine.

Test the storage and worker policy in isolation. Then call FastAPI through its test client and launch an actual worker subprocess, interrupt it after its first commit, poll, and resume. Architecture reference: [ARCHITECTURE.md](../../ARCHITECTURE.md).
