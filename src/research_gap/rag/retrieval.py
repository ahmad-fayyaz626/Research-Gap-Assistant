"""Search indexed vectors and resolve the returned IDs through SQLite."""

from .contracts import RetrievalOutcome, RetrievalQuery, RetrievedPassage
from .store import PassageIndex


class LocalRetriever:
    def __init__(self, index: PassageIndex):
        self.index = index

    def ready_documents(self, query: RetrievalQuery):
        if (query.session_id, query.job_id) != self.index.repository.scope:
            return {}
        return {status.document_id: status for status in self.index.ready(query.corpus_id)
                if query.paper is None or (status.document_id, status.study_id, status.version_id) ==
                (query.paper.document_id, query.paper.study_id, query.paper.version_id)}

    def retrieve(self, query: RetrievalQuery) -> RetrievalOutcome:
        ready = self.ready_documents(query)
        if not ready:
            return RetrievalOutcome(status="no_index", reason="scope_has_no_ready_document")
        filters = [{"session_id": query.session_id}, {"job_id": query.job_id},
                   {"document_id": {"$in": list(ready)}}]
        if query.exclude_passage_ids:
            filters.append({"passage_id": {"$nin": list(query.exclude_passage_ids)}})
        try:
            vectors = self.index.embedder.encode_passages([query.query])
            result = self.index.collection.query(query_embeddings=vectors, n_results=query.top_k,
                                                 where={"$and": filters}, include=["metadatas", "distances"])
            scored = []
            for metadata, distance in zip(result["metadatas"][0], result["distances"][0], strict=True):
                status = ready[metadata["document_id"]]
                if (metadata["session_id"], metadata["job_id"], metadata["study_id"], metadata["version_id"]) != (
                    query.session_id, query.job_id, status.study_id, status.version_id,
                ):
                    return RetrievalOutcome(status="error", reason="vector_scope_mismatch")
                passage = self.index.passage(status.document_id, metadata["passage_id"])
                if passage is None or passage.study_id != status.study_id:
                    return RetrievalOutcome(status="error", reason="vector_has_no_committed_passage")
                if passage.id in query.exclude_passage_ids:
                    return RetrievalOutcome(status="error", reason="vector_exclusion_mismatch")
                scored.append((distance, passage, status.version_id))
            scored.sort(key=lambda item: (item[0], item[1].id))
            return RetrievalOutcome(status="ok", hits=tuple(RetrievedPassage(
                passage=passage, score=1.0 - distance, version_id=version_id, rank=rank,
            ) for rank, (distance, passage, version_id) in enumerate(scored, start=1)))
        except Exception as error:
            return RetrievalOutcome(status="error", reason=type(error).__name__)

    def neighbor_passages(self, query: RetrievalQuery, passage_id: str, window: int = 1):
        if query.paper is None or not 1 <= window <= 5:
            raise ValueError("neighbor lookup requires a paper scope and a bounded window")
        if not self.ready_documents(query):
            return ()
        passages = self.index.passages(query.paper.document_id)
        for position, passage in enumerate(passages):
            if passage.id == passage_id:
                return tuple(item for item in passages[max(0, position - window):position + window + 1]
                             if item.id != passage_id and item.id not in query.exclude_passage_ids
                             and (passage.region_id is None or (item.region_id == passage.region_id
                                  and item.page == passage.page)))
        return ()
