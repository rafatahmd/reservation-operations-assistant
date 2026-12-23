import re

import pytest

from task_a_rag.config import Settings
from task_a_rag.models import Chunk, RetrievedChunk
from task_a_rag.pipeline import RagPipeline


class WordEmbedder:
    """Fast, predictable stand-in for the real model: counts words into buckets."""
    name = "word-count"

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = [0.0] * 256
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                vector[sum(map(ord, word)) % 256] += 1.0
            vectors.append(vector if any(vector) else [1.0] * 256)
        return vectors


@pytest.fixture
def embedder():
    return WordEmbedder()


@pytest.fixture
def passage():
    def make(chunk_id="fees#p1", text="A fee of 25% may apply.", title="Fees", version="1.0",
             similarity=0.9):
        return RetrievedChunk(similarity=similarity, chunk=Chunk(
            chunk_id=chunk_id, source=chunk_id.split("#")[0] + ".md", title=title, version=version,
            effective="2026-01-01", owner="Ops", paragraph=1, text=text))
    return make


@pytest.fixture(scope="session")
def real_pipeline(tmp_path_factory):
    """Real embedding model and real policies, in a throwaway index."""
    settings = Settings(_env_file=None, index_dir=tmp_path_factory.mktemp("index"),
                        generator="extractive")
    return RagPipeline.from_settings(settings)
