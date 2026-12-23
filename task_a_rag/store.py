"""Embeddings and the vector store (Chroma, saved on local disk)."""
import hashlib
from pathlib import Path
from typing import Protocol

import chromadb
from chromadb.config import Settings as ChromaSettings

from .models import Chunk, RetrievedChunk


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalEmbedder:
    """Runs a small ONNX model on this machine: no API key, no data sent out."""

    def __init__(self, model_name: str, cache_dir: Path):
        from fastembed import TextEmbedding  # imported here so unit tests start fast

        self.name = model_name
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._model = TextEmbedding(model_name, cache_dir=str(cache_dir))

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(texts)]


class PolicyIndex:
    def __init__(self, index_dir: Path, embedder: Embedder):
        index_dir.mkdir(parents=True, exist_ok=True)
        self._embedder = embedder
        self._client = chromadb.PersistentClient(
            path=str(index_dir), settings=ChromaSettings(anonymized_telemetry=False))
        self._collection = None

    def _fingerprint(self, chunks: list[Chunk]) -> str:
        digest = hashlib.sha256(self._embedder.name.encode())
        for chunk in chunks:
            digest.update(chunk.model_dump_json().encode())
        return digest.hexdigest()[:16]

    def build(self, chunks: list[Chunk]) -> bool:
        """Index the chunks. Returns False if an identical index already exists.

        The collection is named after a hash of the content and model, so
        editing a policy can never leave stale vectors in use.
        """
        name = f"policies-{self._fingerprint(chunks)}"
        existing = {c.name for c in self._client.list_collections()}
        if name in existing:
            collection = self._client.get_collection(name, embedding_function=None)
            if collection.count() == len(chunks):
                self._collection = collection
                return False
            self._client.delete_collection(name)  # a previous build was interrupted

        collection = self._client.create_collection(
            name, embedding_function=None, configuration={"hnsw": {"space": "cosine"}})
        collection.add(
            ids=[c.chunk_id for c in chunks],
            embeddings=self._embedder.embed([c.embedding_text for c in chunks]),
            documents=[c.text for c in chunks],
            metadatas=[{"chunk": c.model_dump_json()} for c in chunks],
        )
        for old in existing - {name}:
            self._client.delete_collection(old)
        self._collection = collection
        return True

    def search(self, query: str, top_k: int) -> list[RetrievedChunk]:
        if self._collection is None:
            raise RuntimeError("Call build() before search()")
        result = self._collection.query(
            query_embeddings=self._embedder.embed([query]),
            n_results=min(top_k, self._collection.count()),
            include=["metadatas", "distances"],
        )
        return [
            RetrievedChunk(chunk=Chunk.model_validate_json(meta["chunk"]), similarity=1 - distance)
            for meta, distance in zip(result["metadatas"][0], result["distances"][0])
        ]
