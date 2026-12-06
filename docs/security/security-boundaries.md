# Security boundaries

These are design requirements for future implementation and review.

| Boundary | Expected control | Feature owner |
| --- | --- | --- |
| User input, papers, and metadata | Treat content as untrusted. It cannot grant permissions, change budgets, or choose arbitrary tool destinations. | Discovery, document processing, AI engines |
| External discovery and downloads | Keep provider destinations constrained. Validate document destinations and redirects and enforce download size and time limits. Acquire permitted content. | Discovery, document processing |
| Model and provider credentials | Load credentials through backend configuration. Keep secrets out of the frontend, fixtures, committed files, and error output. | Backend configuration and API |
| Evidence and run access | Keep evidence scoped to its run. If the project adds a shared deployment, require explicit authorization and access tests. | Storage, workflows, API |
| User-facing results | Render external text safely and distinguish partial coverage, missing evidence, and provider errors. | API and frontend |

Each affected feature's verification document should name the checks for its boundaries. Hosting, authentication, and retention policy remain open until the deployment scope is approved. See the [system architecture](../architecture/system-architecture.md).
