# Hybrid Research Gap Discovery Architecture

The proposed Research Gap Assistant combines direct LLM analysis, retrieval-augmented generation (RAG), a knowledge graph, and evidence verification to discover and evaluate research gaps.

## Architecture Diagram

![Hybrid Research Gap Discovery Architecture showing research discovery, direct LLM analysis, RAG indexing, research comparison, gap discovery, and evidence verification.](image.png)

## Workflow

1. **Research input and orchestration:** A user enters a research idea through a React frontend. A FastAPI backend and LangGraph coordinate the workflow.
2. **Research discovery:** Engine 1 interprets the idea, generates search queries, searches OpenAlex, and retrieves and ranks 20–30 papers.
3. **Document processing:** Accessible PDFs are downloaded, their text is extracted and cleaned, and source metadata is preserved.
4. **Hybrid research understanding:** The processed documents follow two complementary paths:
   - **Path A — Direct LLM analysis:** Engine 2 analyzes individual papers concurrently, extracting problems, methods, datasets, findings, and limitations into structured profiles stored in SQLite.
   - **Path B — RAG indexing:** Paper text is divided into passages, embedded using Sentence Transformers, and stored in ChromaDB with paper, section, page, and source metadata.
5. **Research comparison:** Engine 3 compares structured profiles, identifies common findings and limitations, and builds a knowledge graph of research relationships.
6. **Gap discovery:** Engine 4 combines research observations to generate candidate gaps, retrieving original passages through RAG when needed.
7. **Evidence verification:** Engine 5 searches for both supporting and conflicting evidence, processes additional papers, and assesses each candidate. A gap can be retained, refined and checked again, rejected, or marked uncertain.
8. **Results dashboard:** The final dashboard presents relevant papers, comparison tables, the knowledge graph, research gaps, supporting and conflicting evidence, and suggested research questions.

## Component Roles

| Component | Role |
| --- | --- |
| React | Research input and results dashboard |
| FastAPI | Backend API |
| LangGraph | Workflow orchestration |
| OpenAlex | Paper discovery and verification searches |
| LLM | Paper analysis, comparison, gap generation, and evidence assessment |
| SQLite | Structured paper profiles |
| Sentence Transformers | Passage embeddings |
| ChromaDB | Searchable original paper passages for RAG |
| Knowledge graph | Research patterns and relationships |

Direct LLM analysis provides structured understanding of each paper, while RAG supplies source passages for evidence-based reasoning. The knowledge graph connects research observations, and verification checks whether candidate gaps remain supported after further searches.
