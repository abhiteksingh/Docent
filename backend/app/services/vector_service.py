from pinecone import Pinecone, NotFoundException
from langchain_pinecone import PineconeVectorStore
from fastembed import TextEmbedding
from langchain_core.embeddings import Embeddings
import json
import logging
from threading import Lock
from typing import Awaitable, Callable, List, Tuple
from uuid import uuid4
from langchain_core.documents import Document
from backend.app.config.settings import settings
from fastapi.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

class FastEmbedAdapter(Embeddings):
    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        self.model = TextEmbedding(model_name=model_name)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [embedding.tolist() for embedding in self.model.embed(texts, batch_size=1)]

    def embed_query(self, text: str) -> List[float]:
        return next(self.model.embed([text])).tolist()

class PineconeVectorService:
    def __init__(self):
        model_name = settings.embedding_model
        expected_dimension = TextEmbedding.get_embedding_size(model_name)
        self.pc = Pinecone(api_key=settings.pinecone_api_key)
        self.index_name = settings.pinecone_index_name

        try:
            description = self.pc.describe_index(self.index_name)
        except NotFoundException:
            message = "Create the Pinecone index named in PINECONE_INDEX_NAME before starting Docent."
            logger.error(message)
            raise RuntimeError(message) from None

        if description.dimension != expected_dimension:
            message = (
                f"The embedding model requires {expected_dimension} dimensions, "
                f"but the configured Pinecone index uses {description.dimension}."
            )
            logger.error(message)
            raise ValueError(message)
        if description.metric != "cosine":
            message = "The configured Pinecone index must use cosine similarity."
            logger.error(message)
            raise ValueError(message)

        self.embeddings = FastEmbedAdapter(model_name=model_name)
        self.index = self.pc.Index(host=description.host)

    async def check_readiness(self, timeout_seconds: float) -> None:
        await run_in_threadpool(self.index.describe_index_stats, _request_timeout=timeout_seconds)

    async def create_index(
        self, chat_id: str, chunks: List[dict], *, check_owner: Callable[[], Awaitable[None]] | None = None
    ) -> None:
        batch_size = 32
        for offset in range(0, len(chunks), batch_size):
            batch = chunks[offset:offset + batch_size]
            embeddings = await run_in_threadpool(self.embeddings.embed_documents, [chunk["child"] for chunk in batch])
            vectors = [
                (str(uuid4()), embedding, {
                    "text": chunk["child"], "parent_content": chunk["parent"],
                    "page": chunk["page"], "filename": chunk.get("filename", ""),
                    "source_id": chunk.get("source_id", ""),
                })
                for chunk, embedding in zip(batch, embeddings, strict=True)
            ]
            if check_owner is not None:
                await check_owner()
            await run_in_threadpool(self.index.upsert, vectors=vectors, namespace=chat_id)

    async def similarity_search(self, chat_id: str, query: str, k: int = 3, filter: dict = None) -> List[Tuple[Document, float]]:
        def _search():
            vector_store = PineconeVectorStore(
                index=self.index,
                embedding=self.embeddings,
                namespace=chat_id
            )
            raw_results = vector_store.similarity_search_with_score(query, k=k, filter=filter, namespace=chat_id)
            mapped_results = []
            for doc, score in raw_results:
                parent_content = doc.metadata.get("parent_content", doc.page_content)
                page = doc.metadata.get("page", 1)
                filename = doc.metadata.get("filename", "")
                parent_doc = Document(
                    page_content=parent_content,
                    metadata={
                        "page": page,
                        "filename": filename,
                        "source_id": doc.metadata.get("source_id", ""),
                        "child_content": doc.page_content
                    }
                )
                mapped_results.append((parent_doc, score))
            return mapped_results
        return await run_in_threadpool(_search)

    async def delete_index(self, chat_id: str) -> None:
        if getattr(self, "index", None) is None:
            raise RuntimeError("Pinecone index is unavailable")

        def _delete():
            try:
                self.index.delete(delete_all=True, namespace=chat_id)
            except NotFoundException as exc:
                try:
                    body = json.loads(exc.body)
                except (TypeError, ValueError):
                    body = None
                if exc.status != 404 or not isinstance(body, dict) or body.get("message") != "Namespace not found":
                    raise
            else:
                logger.info("Deleted all vectors in Pinecone namespace: %s", chat_id)

        await run_in_threadpool(_delete)


_shared_vector_service: PineconeVectorService | None = None
_vector_service_lock = Lock()


def get_shared_vector_service() -> PineconeVectorService:
    global _shared_vector_service
    with _vector_service_lock:
        if _shared_vector_service is None:
            _shared_vector_service = PineconeVectorService()
        return _shared_vector_service
