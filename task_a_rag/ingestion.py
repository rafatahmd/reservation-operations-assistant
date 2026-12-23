"""Load policy files and split them into citable chunks. Fully deterministic."""
import re
from datetime import date
from pathlib import Path

from .models import Chunk, PolicyDocument

_META = re.compile(r"^Version:\s*(\S+)\s*\|\s*Effective:\s*(\d{4}-\d{2}-\d{2})\s*\|\s*Owner:\s*(.+)$")


class PolicyFormatError(ValueError):
    """A policy file is missing its title, metadata or body."""


def parse_policy(source: str, text: str) -> PolicyDocument:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 3 or not lines[0].startswith("# "):
        raise PolicyFormatError(f"{source}: expected a '# title', a metadata line and a body")
    meta = _META.match(lines[1])
    if not meta:
        raise PolicyFormatError(f"{source}: bad metadata line {lines[1]!r}")
    return PolicyDocument(
        source=source,
        title=lines[0][2:].strip(),
        version=meta[1],
        effective=date.fromisoformat(meta[2]),
        owner=meta[3].strip(),
        paragraphs=lines[2:],
    )


def load_policies(policy_dir: Path) -> list[PolicyDocument]:
    files = sorted(policy_dir.glob("*.md"))
    if not files:
        raise FileNotFoundError(f"No policy files (*.md) in {policy_dir}")
    return [parse_policy(f.name, f.read_text(encoding="utf-8")) for f in files]


def split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def _split_long(text: str, max_chars: int) -> list[str]:
    """Pack whole sentences up to max_chars. A sentence is never cut."""
    parts: list[str] = []
    for sentence in split_sentences(text):
        if parts and len(parts[-1]) + 1 + len(sentence) <= max_chars:
            parts[-1] += " " + sentence
        else:
            parts.append(sentence)
    return parts


def chunk_policies(docs: list[PolicyDocument], max_chars: int) -> list[Chunk]:
    """One chunk per paragraph: in this pack each paragraph is one rule."""
    chunks = []
    for doc in docs:
        for number, paragraph in enumerate(doc.paragraphs, start=1):
            parts = [paragraph] if len(paragraph) <= max_chars else _split_long(paragraph, max_chars)
            for i, part in enumerate(parts, start=1):
                suffix = f".{i}" if len(parts) > 1 else ""
                chunks.append(Chunk(
                    chunk_id=f"{Path(doc.source).stem}#p{number}{suffix}",
                    source=doc.source, title=doc.title, version=doc.version,
                    effective=doc.effective, owner=doc.owner, paragraph=number, text=part,
                ))
    return chunks
