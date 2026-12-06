# Technology stack

These choices come from the project brief and hybrid design. They are the proposed baseline for implementation and do not indicate installed dependencies. Choose and lock versions in the relevant feature plan.

| Layer | Technology | Role |
| --- | --- | --- |
| Frontend | React, Vite, Cytoscape.js | Research intake, dashboard, and interactive graph. Tailwind CSS remains proposed. |
| API and contracts | Python 3.11+, FastAPI, Pydantic | Backend runtime, HTTP boundary, validated research contracts and structured model outputs. |
| Network and concurrency | HTTPX, asyncio, asyncio.Semaphore | External requests and bounded paper processing. |
| AI and orchestration | Configurable LLM provider, LangChain, LangGraph | Model calls and task prompts, with LangChain as integration support where useful. LangGraph owns workflow routing and state transitions. Model and provider remain open. |
| Literature and documents | OpenAlex, PyMuPDF | Scholarly discovery, verification searches, and parsing permitted PDFs. |
| Retrieval | Sentence Transformers, ChromaDB | Passage embeddings and a rebuildable search index. |
| Research data and graph | SQLite, NetworkX | Structured research records and graph construction. Cytoscape.js renders the graph. |
| Development and review | uv, Ruff, pytest, Git, GitHub Actions | Dependency management, linting, repeatable tests, and CI as features are implemented. |
| Packaging | Docker when needed | Package the application if the deployment plan calls for it. |

The local semester baseline uses SQLite and ChromaDB. A shared deployment may need different job execution, authentication, and storage choices. Review those in the relevant decision record before expanding deployment scope. See the [decision index](decisions/README.md).
