# ADR-001 — FastAPI and a modular monolith

**Status:** Proposed

**Context.** Five research engines share paper metadata, evidence references, and provider integrations. They need clear boundaries and independent tests within a semester-sized project.

**Decision.** Use FastAPI as the transport boundary and organize the backend as one modular application. Keep engines callable without an HTTP request. Use Pydantic contracts at system and module boundaries.

**Trade-off.** A single application keeps integration and local operation simple. It also makes dependency discipline important because modules can easily import each other's internals. Independent services would add coordination and deployment work.

**Revisit when** a measured scaling or isolation need calls for separating a component.
