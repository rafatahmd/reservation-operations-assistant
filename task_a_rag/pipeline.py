"""The RAG flow: retrieve -> evidence gate -> conflict check -> generate -> validate."""
import re
import time

from .config import Settings
from .generators import (ClaudeGenerator, ExtractiveGenerator, Generator, GeneratorUnavailable)
from .ingestion import chunk_policies, load_policies
from .models import Citation, Draft, RagAnswer, RetrievedChunk
from .store import LocalEmbedder, PolicyIndex

NOT_COVERED = ("The policy documents I have don't cover this, so I can't give a policy answer. "
               "Please check with a human agent.")
MAX_QUESTION_CHARS = 1000


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def split_question(question: str) -> list[str]:
    """Split "How much ..., and how long ...?" into its separate questions."""
    parts = re.split(r",?\s+and\s+(?=(?:how|what|when|where|who|which|why|can|is|are|do|does|will)\b)",
                     question, flags=re.IGNORECASE)
    return parts if len(parts) > 1 else []


def find_version_conflict(passages: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Passages from different versions of the same policy, if their text differs."""
    for first in passages:
        same_policy = [p for p in passages if p.chunk.title == first.chunk.title]
        if (len({p.chunk.version for p in same_policy}) > 1
                and len({p.chunk.text for p in same_policy}) > 1):
            return same_policy
    return []


def validation_error(draft: Draft, question: str, passages: list[RetrievedChunk]) -> str | None:
    """Checks we can enforce in code, whatever the model claims."""
    by_id = {p.chunk.chunk_id: p.chunk for p in passages}
    if not draft.cited_chunk_ids:
        return "the draft answer cited no source"
    if any(cid not in by_id for cid in draft.cited_chunk_ids):
        return "the draft answer cited a source that was not retrieved"
    if draft.status == "conflicting_evidence" and len(set(draft.cited_chunk_ids)) < 2:
        return "the draft reported a conflict without citing both sides"
    # Remove citation markers first, so "[02_...#p1]" is not read as numbers.
    answer = draft.answer
    for cid in by_id:
        answer = answer.replace(f"[{cid}]", "")
    allowed = _numbers(question).union(*(_numbers(by_id[c].text) for c in draft.cited_chunk_ids))
    if _numbers(answer) - allowed:
        return "the draft answer contained a number that is not in its sources"
    return None


class RagPipeline:
    def __init__(self, index: PolicyIndex, generator: Generator, top_k: int, min_similarity: float):
        self._index = index
        self._generator = generator
        self._top_k = top_k
        self._min_similarity = min_similarity

    @classmethod
    def from_settings(cls, settings: Settings) -> "RagPipeline":
        index = PolicyIndex(settings.index_dir,
                            LocalEmbedder(settings.embedding_model, settings.model_cache_dir))
        index.build(chunk_policies(load_policies(settings.policy_dir), settings.max_chunk_chars))
        if settings.generator == "claude":
            key = settings.anthropic_api_key
            generator = ClaudeGenerator(settings.claude_model, settings.claude_timeout_s,
                                        key.get_secret_value() if key else None)
        else:
            generator = ExtractiveGenerator()
        return cls(index, generator, settings.top_k, settings.min_similarity)

    def search(self, question: str) -> list[RetrievedChunk]:
        question = question.strip()
        if not question:
            raise ValueError("The question is empty")
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"The question is longer than {MAX_QUESTION_CHARS} characters")
        hits = {h.chunk.chunk_id: h for h in self._index.search(question, self._top_k)}
        leads = {}
        for part in split_question(question):
            best = self._index.search(part, 1)[0]
            if best.similarity >= self._min_similarity:
                leads[best.chunk.chunk_id] = best.model_copy(update={"leads_part": True})
        # Best match per part first, then the matches for the whole question.
        return list((leads | {k: h for k, h in hits.items() if k not in leads}).values())[: self._top_k]

    def ask(self, question: str) -> RagAnswer:
        started = time.perf_counter()
        passages = self.search(question)
        result = self._answer(question.strip(), passages)
        result.top_similarity = round(max(p.similarity for p in passages), 4) if passages else None
        result.retrieved = [(p.chunk.chunk_id, round(p.similarity, 4)) for p in passages]
        result.min_similarity = self._min_similarity
        result.latency_ms = round((time.perf_counter() - started) * 1000, 1)
        return result

    def _answer(self, question: str, passages: list[RetrievedChunk]) -> RagAnswer:
        def reply(status, answer, cited=(), limitation=None, **extra):
            chunks = {p.chunk.chunk_id: p.chunk for p in passages}
            citations = [
                Citation(chunk_id=c.chunk_id, source=c.source, title=c.title,
                         version=c.version, paragraph=c.paragraph, quote=c.text)
                for c in (chunks[cid] for cid in dict.fromkeys(cited))
            ]
            return RagAnswer(question=question, status=status, answer=answer, citations=citations,
                             limitation=limitation, generator=self._generator.name, **extra)

        if not passages or max(p.similarity for p in passages) < self._min_similarity:
            return reply("insufficient_evidence", NOT_COVERED,
                         limitation="No policy passage was similar enough to the question.")

        relevant = [p for p in passages if p.similarity >= self._min_similarity]
        if conflict := find_version_conflict(relevant):
            versions = ", ".join(sorted({p.chunk.version for p in conflict}))
            return reply("conflicting_evidence",
                         f"I found different versions ({versions}) of the "
                         f"\"{conflict[0].chunk.title}\" document, and they don't say the same "
                         "thing. A human needs to confirm which one applies.",
                         [p.chunk.chunk_id for p in conflict],
                         "Conflicting policy versions were retrieved.")
        try:
            draft, usage = self._generator.generate(question, passages)
        except GeneratorUnavailable as exc:
            return reply("unavailable",
                         "I can't answer right now because the answer service is temporarily "
                         "unavailable. Please try again or contact a human agent.",
                         limitation=f"Answer generation failed: {exc}")

        if draft.status == "insufficient_evidence":
            # Fixed wording, so an unsupported claim can't slip through here.
            return reply("insufficient_evidence", NOT_COVERED, usage=usage,
                         limitation="The passages found do not answer the question.")
        if problem := validation_error(draft, question, passages):
            return reply("insufficient_evidence", NOT_COVERED, usage=usage,
                         limitation=f"Answer withheld: {problem}.")
        limitation = ("The policies found conflict, so a human must decide."
                      if draft.status == "conflicting_evidence" else None)
        return reply(draft.status, draft.answer, draft.cited_chunk_ids, limitation, usage=usage)
