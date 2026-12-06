# Milestone 2 — Local job lifecycle

Submit a research idea to the local API. The API validates it, saves a session and queued job together, and returns their IDs. The caller can poll the job by those IDs while a separate worker runs a fixed example.

- Accept a nonblank idea and optional date range and language. Reject invalid input before creating a job.
- Report queued, running, completed, or failed status, with the current stage, checkpoint count, fixture coverage, and any result or safe error message.
- Process one job at a time. A restarted worker resumes the running job before taking another. A committed step and its output appear once.
- Keep reads scoped to the session and job. An unknown ID or mismatched pair returns no job details.
- Use the synthetic Milestone 1 example. No live model, search, document acquisition, or browser UI is required for this milestone.
