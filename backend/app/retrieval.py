"""
The search over the law: meaning search (Chroma) and keyword search (BM25) are
combined, then reordered by a reranker. It is built once, when the app starts.
"""

from typing import Any, List

from langchain_classic.retrievers import EnsembleRetriever
from langchain_classic.retrievers.contextual_compression import (
    ContextualCompressionRetriever,
)
from langchain_community.retrievers import BM25Retriever
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.documents.compressor import BaseDocumentCompressor
from langchain_core.retrievers import BaseRetriever

from backend.app.keywords import keywords

PREFIX = "Represent this sentence for searching relevant passages: "
FETCH = 15  # chunks each search returns
# Share of keyword search when it is combined with meaning search
KEYWORD_WEIGHT = 0.2


class MeaningRetriever(BaseRetriever):
    embedder: Any
    collection: Any

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> List[Document]:
        vector = self.embedder.encode([PREFIX + query], normalize_embeddings=True)
        results = self.collection.query(
            query_embeddings=vector.tolist(),
            n_results=FETCH,
            include=["documents", "metadatas"],
        )
        return [
            Document(page_content=text, metadata={**meta, "id": chunk_id})
            for chunk_id, text, meta in zip(
                results["ids"][0], results["documents"][0], results["metadatas"][0]
            )
        ]


class Reranker(BaseDocumentCompressor):
    model: Any

    def compress_documents(self, documents, query, callbacks=None):
        if not documents:
            return []

        scores = self.model.score([[query, doc.page_content] for doc in documents])
        for doc, score in zip(documents, scores):
            doc.metadata["score"] = float(score)

        # Documents arrive in search order. The reranker alone misses many right
        # sections for everyday questions, so combine both ranks.
        order = range(len(documents))
        by_score = sorted(order, key=lambda i: scores[i], reverse=True)
        combined = {
            i: 1 / (60 + rerank_position) + 1 / (60 + i)
            for rerank_position, i in enumerate(by_score)
        }
        return [documents[i] for i in sorted(combined, key=combined.get, reverse=True)]


def keyword_retriever(collection):
    """
    Keyword search over the same chunks as the meaning search, so the two cannot
    get out of step.
    """
    stored = collection.get(include=["documents", "metadatas"])
    documents = [
        Document(page_content=text, metadata={**meta, "id": chunk_id})
        for chunk_id, text, meta in zip(
            stored["ids"], stored["documents"], stored["metadatas"]
        )
    ]
    retriever = BM25Retriever.from_documents(documents, preprocess_func=keywords)
    retriever.k = FETCH
    return retriever


def build_search(embedder, collection, reranker):
    """Returns a retriever: invoke(question) gives chunks, best first."""
    ensemble = EnsembleRetriever(
        retrievers=[
            MeaningRetriever(embedder=embedder, collection=collection),
            keyword_retriever(collection),
        ],
        weights=[1 - KEYWORD_WEIGHT, KEYWORD_WEIGHT],
    )
    return ContextualCompressionRetriever(
        base_compressor=Reranker(model=reranker), base_retriever=ensemble
    )
