"""Typed data passed between pipeline steps."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class PolicyDocument(BaseModel):
    source: str  # file name
    title: str
    version: str
    effective: date
    owner: str
    paragraphs: list[str] = Field(min_length=1)


class Chunk(BaseModel):
    chunk_id: str  # e.g. "02_cancellation_policy#p2"
    source: str
    title: str
    version: str
    effective: date
    owner: str
    paragraph: int
    text: str

    @property
    def embedding_text(self) -> str:
        # The title gives short paragraphs the context they lose on their own.
        return f"{self.title}: {self.text}"


class RetrievedChunk(BaseModel):
    chunk: Chunk
    similarity: float
    # True if this is the best match for one part of a multi-part question.
    leads_part: bool = False


class Citation(BaseModel):
    chunk_id: str
    source: str
    title: str
    version: str
    paragraph: int
    quote: str


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0


Status = Literal["answered", "insufficient_evidence", "conflicting_evidence", "unavailable"]


class Draft(BaseModel):
    """What a generator proposes. The pipeline validates it before use."""
    status: Literal["answered", "insufficient_evidence", "conflicting_evidence"]
    answer: str
    cited_chunk_ids: list[str]


class RagAnswer(BaseModel):
    question: str
    status: Status
    answer: str
    citations: list[Citation] = []
    limitation: str | None = None
    generator: str
    top_similarity: float | None = None
    latency_ms: float = 0
    # How the search went: chunk ID and similarity for each passage, and the cutoff used.
    retrieved: list[tuple[str, float]] = []
    min_similarity: float = 0
    usage: Usage = Usage()
