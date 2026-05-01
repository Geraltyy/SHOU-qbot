from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import requests
from langchain_core.documents import Document

from app.config import config
from app.utils.logger import logger


SIMPLE_STORE_FILENAME = "simple_store.json"
EMBEDDING_STORE_FILENAME = "embedding_store.json"
MANIFEST_FILENAME = "manifest.json"
ASCII_TOKEN_PATTERN = re.compile(r"[a-z0-9_]+")
EMBEDDING_REQUEST_TIMEOUT_SECONDS = 60
EMBEDDING_BATCH_SIZE = 16


class SearchStore(Protocol):
    def save_local(self, folder_path: str) -> None: ...
    def similarity_search(self, question: str, k: int) -> list[Document]: ...


@dataclass
class BuildResult:
    file_count: int
    chunk_count: int
    deduplicated_chunk_count: int
    added_file_count: int
    updated_file_count: int
    deleted_file_count: int
    unchanged_file_count: int
    skipped_duplicate_chunk_count: int


@dataclass
class StoredChunk:
    source: str
    chunk_id: int
    content: str


@dataclass
class EmbeddedChunk(StoredChunk):
    embedding: list[float]


@dataclass
class FileSnapshot:
    source: str
    content_hash: str
    chunk_hashes: list[str]
    chunk_count: int


class EmbeddingClient:
    def __init__(self):
        self.base_url = config.SILICONFLOW_BASE_URL.rstrip("/")
        self.api_key = config.SILICONFLOW_API_KEY_EMBEDDING
        self.model = config.EMBEDDING_MODEL

    def embed_query(self, text: str) -> list[float]:
        embeddings = self.embed_documents([text])
        return embeddings[0] if embeddings else []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.api_key:
            raise RuntimeError("SILICONFLOW_API_KEY_embedding is not configured.")

        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            batch = texts[start:start + EMBEDDING_BATCH_SIZE]
            vectors.extend(self._embed_batch(batch))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        response = requests.post(
            f"{self.base_url}/embeddings",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": texts,
                "encoding_format": "float",
            },
            timeout=EMBEDDING_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") or []
        data.sort(key=lambda item: int(item.get("index", 0)))
        return [[float(value) for value in item.get("embedding", [])] for item in data]


class SimpleStore:
    def __init__(self, chunks: list[StoredChunk]):
        self.chunks = chunks

    @classmethod
    def from_documents(cls, documents: list[Document]) -> "SimpleStore":
        return cls(
            chunks=[
                StoredChunk(
                    source=str(doc.metadata.get("source", "unknown.txt")),
                    chunk_id=int(doc.metadata.get("chunk_id", index + 1)),
                    content=doc.page_content,
                )
                for index, doc in enumerate(documents)
            ]
        )

    @classmethod
    def load_local(cls, folder_path: str) -> "SimpleStore":
        file_path = os.path.join(folder_path, SIMPLE_STORE_FILENAME)
        with open(file_path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        return cls(
            chunks=[
                StoredChunk(
                    source=str(item.get("source", "unknown.txt")),
                    chunk_id=int(item.get("chunk_id", index + 1)),
                    content=str(item.get("content", "")),
                )
                for index, item in enumerate(payload.get("chunks", []))
            ]
        )

    def save_local(self, folder_path: str) -> None:
        os.makedirs(folder_path, exist_ok=True)
        file_path = os.path.join(folder_path, SIMPLE_STORE_FILENAME)
        with open(file_path, "w", encoding="utf-8") as file:
            json.dump({"chunks": [asdict(chunk) for chunk in self.chunks]}, file, ensure_ascii=False, indent=2)

    def similarity_search(self, question: str, k: int) -> list[Document]:
        query_text = question.strip().lower()
        if not query_text:
            return []

        query_terms = self._extract_terms(query_text)
        scored_chunks: list[tuple[float, StoredChunk]] = []

        for chunk in self.chunks:
            content = chunk.content.strip()
            normalized_content = content.lower()
            normalized_source = chunk.source.lower()
            score = 0.0

            if query_text in normalized_content:
                score += max(20.0, len(query_text))

            for term in query_terms:
                content_hits = normalized_content.count(term)
                if content_hits:
                    score += content_hits * (6.0 if len(term) > 1 else 2.0)

                if term in normalized_source:
                    score += 3.0

            if score > 0:
                scored_chunks.append((score, chunk))

        scored_chunks.sort(key=lambda item: item[0], reverse=True)
        return [_chunk_to_document(chunk) for _, chunk in scored_chunks[:k]]

    @staticmethod
    def _extract_terms(text: str) -> set[str]:
        terms = {match.group(0) for match in ASCII_TOKEN_PATTERN.finditer(text)}
        compact_text = "".join(text.split())
        if compact_text:
            terms.add(compact_text)

        cjk_chars = [char for char in compact_text if "\u4e00" <= char <= "\u9fff"]
        terms.update(cjk_chars)

        for index in range(len(cjk_chars) - 1):
            terms.add("".join(cjk_chars[index:index + 2]))

        return {term for term in terms if term}


class EmbeddingStore:
    def __init__(self, chunks: list[EmbeddedChunk], embeddings_client: Any):
        self.chunks = chunks
        self.embeddings_client = embeddings_client

    @classmethod
    def from_documents(cls, documents: list[Document], embeddings_client: Any) -> "EmbeddingStore":
        texts = [doc.page_content for doc in documents]
        vectors = embeddings_client.embed_documents(texts)
        chunks = [
            EmbeddedChunk(
                source=str(doc.metadata.get("source", "unknown.txt")),
                chunk_id=int(doc.metadata.get("chunk_id", index + 1)),
                content=doc.page_content,
                embedding=[float(item) for item in vectors[index]],
            )
            for index, doc in enumerate(documents)
        ]
        return cls(chunks=chunks, embeddings_client=embeddings_client)

    @classmethod
    def load_local(cls, folder_path: str, embeddings_client: Any) -> "EmbeddingStore":
        file_path = os.path.join(folder_path, EMBEDDING_STORE_FILENAME)
        with open(file_path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        chunks = [
            EmbeddedChunk(
                source=str(item.get("source", "unknown.txt")),
                chunk_id=int(item.get("chunk_id", index + 1)),
                content=str(item.get("content", "")),
                embedding=[float(value) for value in item.get("embedding", [])],
            )
            for index, item in enumerate(payload.get("chunks", []))
        ]
        return cls(chunks=chunks, embeddings_client=embeddings_client)

    def save_local(self, folder_path: str) -> None:
        os.makedirs(folder_path, exist_ok=True)
        file_path = os.path.join(folder_path, EMBEDDING_STORE_FILENAME)
        with open(file_path, "w", encoding="utf-8") as file:
            json.dump({"chunks": [asdict(chunk) for chunk in self.chunks]}, file, ensure_ascii=False)

    def similarity_search(self, question: str, k: int) -> list[Document]:
        query_text = question.strip()
        if not query_text or not self.chunks:
            return []

        query_embedding = [float(item) for item in self.embeddings_client.embed_query(query_text)]
        query_norm = _vector_norm(query_embedding)
        if query_norm == 0:
            return []

        scored_chunks: list[tuple[float, EmbeddedChunk]] = []
        for chunk in self.chunks:
            chunk_norm = _vector_norm(chunk.embedding)
            if chunk_norm == 0:
                continue
            similarity = _dot_product(query_embedding, chunk.embedding) / (query_norm * chunk_norm)
            scored_chunks.append((similarity, chunk))

        scored_chunks.sort(key=lambda item: item[0], reverse=True)
        return [_chunk_to_document(chunk) for _, chunk in scored_chunks[:k]]


class RAGKnowledgeBase:
    def __init__(self):
        self.vector_store: SearchStore | None = None
        self.backend_name = self._resolve_backend_name()
        self._embeddings = None
        
        from app.agent.rag.reranker import DocumentReranker
        self._reranker = DocumentReranker()

    def build(self) -> BuildResult:
        load_result = self._load_documents()
        documents: list[Document] = load_result["documents"]
        if not documents:
            raise RuntimeError(f"No txt knowledge files found under {config.KNOWLEDGE_DIR}.")

        snapshots: list[FileSnapshot] = load_result["snapshots"]
        skipped_duplicate_chunk_count = int(load_result["skipped_duplicate_chunk_count"])
        previous_manifest = self._load_manifest()
        change_stats = self._calculate_change_stats(previous_manifest, snapshots)

        if self.backend_name == "embedding":
            self.vector_store = EmbeddingStore.from_documents(documents, self._get_embeddings())
        else:
            self.vector_store = SimpleStore.from_documents(documents)

        os.makedirs(config.VECTOR_STORE_DIR, exist_ok=True)
        self._clear_managed_index_files()
        self.vector_store.save_local(config.VECTOR_STORE_DIR)

        result = BuildResult(
            file_count=len(snapshots),
            chunk_count=int(sum(item.chunk_count for item in snapshots)),
            deduplicated_chunk_count=len(documents),
            added_file_count=change_stats["added"],
            updated_file_count=change_stats["updated"],
            deleted_file_count=change_stats["deleted"],
            unchanged_file_count=change_stats["unchanged"],
            skipped_duplicate_chunk_count=skipped_duplicate_chunk_count,
        )
        self._save_manifest(snapshots, result)

        logger.info(
            "RAG store built with backend=%s: files=%s chunks=%s deduplicated_chunks=%s "
            "added=%s updated=%s deleted=%s unchanged=%s skipped_duplicate_chunks=%s",
            self.backend_name,
            result.file_count,
            result.chunk_count,
            result.deduplicated_chunk_count,
            result.added_file_count,
            result.updated_file_count,
            result.deleted_file_count,
            result.unchanged_file_count,
            result.skipped_duplicate_chunk_count,
        )
        return result

    def load(self) -> bool:
        if self.backend_name == "embedding":
            embedding_store_path = os.path.join(config.VECTOR_STORE_DIR, EMBEDDING_STORE_FILENAME)
            if os.path.exists(embedding_store_path):
                self.vector_store = EmbeddingStore.load_local(config.VECTOR_STORE_DIR, self._get_embeddings())
                return True

        simple_store_path = os.path.join(config.VECTOR_STORE_DIR, SIMPLE_STORE_FILENAME)
        if os.path.exists(simple_store_path):
            self.backend_name = "simple"
            self.vector_store = SimpleStore.load_local(config.VECTOR_STORE_DIR)
            return True

        return False

    def query(self, question: str, top_k: int | None = None) -> str:
        if self.vector_store is None and not self.load():
            return "Knowledge base is not built yet. Run `python -m app.agent.rag` first."

        # Fetch more initial docs for better reranking
        initial_k = (top_k or config.RAG_TOP_K) * 3
        docs = self.vector_store.similarity_search(question, k=initial_k)
        
        logger.info("RAG initial search found %d docs for query: %s", len(docs), question)
        if not docs:
            return "No related knowledge found."
            
        try:
            # Rerank the docs
            docs = self._reranker.rerank(question, docs, top_k=top_k or config.RAG_TOP_K)
            logger.info("RAG rerank returned %d docs", len(docs))
        except Exception as e:
            logger.warning(f"Reranking failed, falling back to original search results: {e}")
            docs = docs[:top_k or config.RAG_TOP_K]

        if not docs:
            return "No related knowledge found."

        sections = []
        total_length = 0
        for index, doc in enumerate(docs, start=1):
            source = os.path.basename(doc.metadata.get("source", "unknown.txt"))
            chunk_id = doc.metadata.get("chunk_id", index)
            content = doc.page_content.strip()
            sections.append(f"[Source {index}] {source} / chunk {chunk_id}\n{content}")
            total_length += len(content)
            if total_length >= config.RAG_SCORE_HINT_LIMIT:
                break

        return "\n\n---\n\n".join(sections)

    def _load_documents(self) -> dict[str, Any]:
        config.ensure_directories()
        documents: list[Document] = []
        snapshots: list[FileSnapshot] = []
        seen_chunk_hashes: set[str] = set()
        skipped_duplicate_chunk_count = 0

        for root, _, files in os.walk(config.KNOWLEDGE_DIR):
            for file_name in sorted(files):
                if not file_name.lower().endswith(".txt"):
                    continue

                absolute_path = os.path.join(root, file_name)
                with open(absolute_path, "r", encoding="utf-8") as file:
                    text = file.read().strip()

                if not text:
                    continue

                parts = [part.strip() for part in text.split("###") if part.strip()]
                if not parts:
                    parts = [text]

                relative_source = os.path.relpath(absolute_path, config.KNOWLEDGE_DIR).replace("\\", "/")
                file_chunk_hashes: list[str] = []

                for chunk_index, part in enumerate(parts, start=1):
                    chunk_hash = self._hash_text(part)
                    file_chunk_hashes.append(chunk_hash)

                    if chunk_hash in seen_chunk_hashes:
                        skipped_duplicate_chunk_count += 1
                        continue

                    seen_chunk_hashes.add(chunk_hash)
                    documents.append(
                        Document(
                            page_content=part,
                            metadata={"source": relative_source, "chunk_id": chunk_index},
                        )
                    )

                snapshots.append(
                    FileSnapshot(
                        source=relative_source,
                        content_hash=self._hash_text(text),
                        chunk_hashes=file_chunk_hashes,
                        chunk_count=len(parts),
                    )
                )

        return {
            "documents": documents,
            "snapshots": snapshots,
            "skipped_duplicate_chunk_count": skipped_duplicate_chunk_count,
        }

    def _load_manifest(self) -> dict[str, Any]:
        manifest_path = os.path.join(config.VECTOR_STORE_DIR, MANIFEST_FILENAME)
        if not os.path.exists(manifest_path):
            return {}

        with open(manifest_path, "r", encoding="utf-8") as file:
            payload = json.load(file)

        files = payload.get("files")
        if not isinstance(files, list):
            return {}

        return {
            "backend": payload.get("backend"),
            "generated_at": payload.get("generated_at"),
            "files": {
                str(item.get("source")): str(item.get("content_hash"))
                for item in files
                if isinstance(item, dict) and item.get("source")
            },
        }

    def _save_manifest(self, snapshots: list[FileSnapshot], result: BuildResult) -> None:
        payload = {
            "backend": self.backend_name,
            "generated_at": int(time.time()),
            "summary": asdict(result),
            "files": [asdict(snapshot) for snapshot in snapshots],
        }
        manifest_path = os.path.join(config.VECTOR_STORE_DIR, MANIFEST_FILENAME)
        with open(manifest_path, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)

    @staticmethod
    def _calculate_change_stats(previous_manifest: dict[str, Any], snapshots: list[FileSnapshot]) -> dict[str, int]:
        previous_files = previous_manifest.get("files") or {}
        current_files = {item.source: item.content_hash for item in snapshots}

        added = 0
        updated = 0
        unchanged = 0
        for source, content_hash in current_files.items():
            previous_hash = previous_files.get(source)
            if previous_hash is None:
                added += 1
            elif previous_hash == content_hash:
                unchanged += 1
            else:
                updated += 1

        deleted = sum(1 for source in previous_files if source not in current_files)
        return {"added": added, "updated": updated, "deleted": deleted, "unchanged": unchanged}

    @staticmethod
    def _hash_text(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def _clear_managed_index_files(self) -> None:
        managed_files = (SIMPLE_STORE_FILENAME, EMBEDDING_STORE_FILENAME, MANIFEST_FILENAME)
        for file_name in managed_files:
            absolute_path = os.path.join(config.VECTOR_STORE_DIR, file_name)
            if os.path.isfile(absolute_path):
                os.remove(absolute_path)

    def _resolve_backend_name(self) -> str:
        backend = config.RAG_BACKEND
        if backend in {"simple", "embedding"}:
            return backend

        if config.SILICONFLOW_API_KEY_EMBEDDING:
            return "embedding"

        logger.warning("No embedding API key configured; defaulting RAG backend to simple.")
        return "simple"

    def _get_embeddings(self):
        if self._embeddings is None:
            self._embeddings = EmbeddingClient()
        return self._embeddings


def _chunk_to_document(chunk: StoredChunk) -> Document:
    return Document(
        page_content=chunk.content,
        metadata={"source": chunk.source, "chunk_id": chunk.chunk_id},
    )


def _dot_product(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _vector_norm(vector: list[float]) -> float:
    return math.sqrt(sum(item * item for item in vector))


if __name__ == "__main__":
    config.ensure_directories()
    rag = RAGKnowledgeBase()
    result = rag.build()
    print(
        "RAG build finished with "
        f"backend={rag.backend_name}, files={result.file_count}, chunks={result.chunk_count}, "
        f"deduplicated_chunks={result.deduplicated_chunk_count}, added={result.added_file_count}, "
        f"updated={result.updated_file_count}, deleted={result.deleted_file_count}, "
        f"unchanged={result.unchanged_file_count}, "
        f"skipped_duplicate_chunks={result.skipped_duplicate_chunk_count}."
    )
