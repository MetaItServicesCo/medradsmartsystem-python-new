"""search_kb: the guide in a Chroma index inside this service, searched by meaning and by words,
checked by a reranker. No database, no network: the index is built from the guide when the
image is built (python -m app.kb build) and only read while the service runs.

Small-to-big retrieval. Small pieces are searched, because a small piece matches a
question precisely; the whole context around a hit is what the model reads.

Index (at image build; again at startup only if the guide or the chunking changed):
    each section is cut into blocks by its structure: a table, a bulleted list, a Q and A,
    a paragraph. Each block gives small pieces:
        table      one piece per row, with the header row (and the line that introduces it),
                   and the whole table
        list       one piece per bullet, with the line that introduces it, and the whole list
        Q and A    the question with its answer
        paragraph  windows of 3 sentences, overlapping by 1 (a sentence splitter)
    pieces -> bge-small vectors -> Chroma (cosine); the same pieces -> a BM25 word index in
    memory (stemmed; a word in the section's own title counts three times, parent headings not at all).
Search (per search_kb call):
    query -> top 20 pieces by meaning + top 20 by words (MedRad itself ignored) -> reciprocal
    rank fusion -> a cross-encoder reranker scores the 16 best against the query -> a piece counts as
    evidence above KB_MIN_RERANK, or when a query word is in its section's title and it is
    one of the 10 best hits -> grouped by section (sections the query names first, then by
    score), at most KB_MAX_SECTIONS.
    Each section is returned whole; a long one returns its opening and every block that
    matched, each block whole (a table with all its rows, a list with all its bullets).
Nothing above the bar means no evidence: the agent then says so and escalates.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app import knowledge
from app.config import settings

logger = logging.getLogger("public_agent.kb")

WINDOW, STRIDE = 3, 2        # sentences per paragraph piece, and the step (so 1 sentence overlaps)
PARENT_MAX_CHARS = 1500      # ~375 tokens: up to this a section is returned whole
CANDIDATES = 20              # taken from each of the two searches before fusing
RRF_K = 60                   # the usual reciprocal-rank-fusion constant
RERANK_TOP = 16              # the best fused pieces the reranker scores (12 missed 2 golden questions)
RERANK_CHARS = 400           # what it reads of each: ~0.5 s a search on one core, same results as all of it
TITLE_MATCH_TOP = 10         # a title match counts only for the 10 best fused hits
TITLE_WEIGHT = 3             # a word in a section's own title counts this many times in word search
BM25_K1, BM25_B = 1.2, 0.75  # the usual BM25 constants
COLLECTION = "medrad_guide"
# The whole guide is about MedRad: the word matches every piece, so word search ignores it.
WORDS_IGNORE = frozenset({"medrad"})
# Title words that say nothing about a section's subject ("MedRad in brief", "Words used in MedRad").
TITLE_IGNORE = frozenset({"medrad", "use", "uses", "used", "using", "word", "words", "general", "question",
                          "questions", "brief", "glance", "plain", "all"})
# Common English words that carry no meaning for search.
STOP_WORDS = frozenset("""
a about above after again against all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have
having he her here hers him his how i if in into is it its itself just me more most my no nor not
now of off on once only or other our ours out over own same she should so some such than that the
their theirs them then there these they this those through to too under until up very was we were
what when where which while who whom why will with would you your yours
""".split())
# bge models are trained with this instruction in front of questions (not passages).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_NUMBER = re.compile(r"^\d+\.\s*")
_WORD = re.compile(r"[a-z0-9]+")

_model: Any = None
_reranker: Any = None
_stemmer: Any = None
_collection: Any = None
_ready = False


# ------------------------------------------------------------------ chunking

@dataclass(frozen=True)
class Piece:
    section: int   # index into knowledge.SECTIONS
    block: int     # index into that section's blocks
    text: str


def _blocks(body: str) -> list[tuple[str, str, list[str]]]:
    """(kind, introducing line, lines) for each block of a section, in order."""
    blocks: list[tuple[str, str, list[str]]] = []
    lead = ""
    for line in (raw.strip() for raw in body.splitlines()):
        if not line:
            continue
        if " | " in line:
            kind = "table"
        elif line.startswith("- "):
            kind = "list"
        elif line.startswith("Q:"):
            kind = "qa"
        elif line.startswith("A:") and blocks and blocks[-1][0] == "qa":
            blocks[-1][2].append(line)
            continue
        elif line.endswith(":"):
            lead = line  # "What you can do in Rentals:" belongs to the block after it
            continue
        else:
            kind = "text"
        if kind in ("table", "list") and blocks and blocks[-1][0] == kind and not lead:
            blocks[-1][2].append(line)
            continue
        blocks.append((kind, lead, [line]))
        lead = ""
    if lead:  # an introducing line with nothing after it still counts
        blocks.append(("text", "", [lead]))
    return blocks


def _block_text(block: tuple[str, str, list[str]]) -> str:
    _kind, lead, lines = block
    return "\n".join(([lead] if lead else []) + lines)


def _pieces_of(block: tuple[str, str, list[str]]) -> list[str]:
    kind, lead, lines = block
    head = [lead] if lead else []
    # Tables and lists are also searched whole, for questions about all of them ("which modules are there").
    if kind == "table" and len(lines) > 1:
        return ["\n".join(head + [lines[0], row]) for row in lines[1:]] + [_block_text(block)]
    if kind == "list":
        return ["\n".join(head + [item]) for item in lines] + ([_block_text(block)] if len(lines) > 1 else [])
    if kind == "text":
        sentences = _SENTENCE.split(" ".join(lines))
        if len(sentences) <= WINDOW:
            return ["\n".join(head + [" ".join(sentences)])]
        starts = range(0, len(sentences) - WINDOW + STRIDE, STRIDE)
        return ["\n".join(head + [" ".join(sentences[s:s + WINDOW])]) for s in starts]
    return [_block_text(block)]  # a Q and A, or a table with only a header


def title(section: int) -> str:
    """The section's own name without its number, such as "Rentals" or "General questions"."""
    return _NUMBER.sub("", knowledge.SECTIONS[section][0].split(" > ")[-1])


_BLOCKS = [_blocks(body) for _heading, body in knowledge.SECTIONS]
_PIECES = [Piece(s, b, text) for s, blocks in enumerate(_BLOCKS)
           for b, block in enumerate(blocks) for text in _pieces_of(block)]


def pieces() -> list[Piece]:
    """Every searchable piece of the guide, in order."""
    return _PIECES


def context(section: int, matched: set[int]) -> str:
    """What the model reads for a section: all of it, or its opening and each matched block whole."""
    body = knowledge.SECTIONS[section][1]
    if len(body) <= PARENT_MAX_CHARS:
        return body
    keep = sorted({0} | matched)
    return "\n".join(_block_text(_BLOCKS[section][b]) for b in keep)


def version() -> str:
    """Changes whenever the guide, the chunking or the model changes: the trigger to rebuild the index."""
    key = f"{settings.KB_EMBED_MODEL}|pieces-v2|{WINDOW}|{STRIDE}|{knowledge.TEXT}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ word search (BM25, in memory)

def _terms(text: str, ignore: frozenset[str] = frozenset()) -> list[str]:
    """Stemmed words, without stop words: "Rentals billed" -> ["rental", "bill"]."""
    global _stemmer
    if _stemmer is None:
        from py_rust_stemmers import SnowballStemmer

        _stemmer = SnowballStemmer("english")
    words = [w for w in _WORD.findall(text.lower()) if len(w) > 1 and w not in STOP_WORDS and w not in ignore]
    return [_stemmer.stem_word(w) for w in words]


class _WordIndex:
    def __init__(self, items: list[Piece]) -> None:
        self.docs = []
        self.titles = []
        for p in items:
            # Only the section's own title, not its parent heading: "Service and equipment
            # modules" would put "modules" in half the guide and hide "All modules at a glance".
            own = _terms(title(p.section))
            self.docs.append(Counter(own * TITLE_WEIGHT + _terms(p.text)))
            self.titles.append(set(_terms(title(p.section), TITLE_IGNORE)))
        self.lengths = [sum(d.values()) for d in self.docs]
        self.average = sum(self.lengths) / len(self.lengths)
        counts = Counter(term for d in self.docs for term in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in counts.items()}

    def top(self, query: str, n: int) -> list[int]:
        terms = set(_terms(query, WORDS_IGNORE))
        scores = []
        for i, doc in enumerate(self.docs):
            score = 0.0
            for t in terms & doc.keys():
                f = doc[t]
                score += self.idf[t] * f * (BM25_K1 + 1) / (f + BM25_K1 * (1 - BM25_B + BM25_B * self.lengths[i] / self.average))
            if score > 0:
                scores.append((score, i))
        return [i for _s, i in sorted(scores, reverse=True)[:n]]

    def title_match(self, query: str, i: int) -> bool:
        return bool(self.titles[i] & set(_terms(query, TITLE_IGNORE)))


_words: _WordIndex | None = None


# ------------------------------------------------------------------ models and the Chroma index

def _embed(texts: list[str]) -> list[list[float]]:
    global _model
    if _model is None:
        from fastembed import TextEmbedding  # loaded only when search is in use

        # One thread: the container has one CPU and answers one visitor at a time per worker.
        _model = TextEmbedding(settings.KB_EMBED_MODEL, cache_dir=settings.KB_MODEL_DIR or None, threads=1)
    return [vector.tolist() for vector in _model.embed(texts)]


def _rerank(query: str, texts: list[str]) -> list[float]:
    global _reranker
    if _reranker is None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        _reranker = TextCrossEncoder(settings.KB_RERANK_MODEL, cache_dir=settings.KB_MODEL_DIR or None, threads=1)
    return [float(score) for score in _reranker.rerank(query, texts)]


def _labelled(piece: Piece) -> str:
    return f"{title(piece.section)}: {piece.text}"


def _client() -> Any:
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    return chromadb.PersistentClient(path=settings.KB_INDEX_DIR, settings=ChromaSettings(anonymized_telemetry=False))


def build() -> int:
    """Embed every piece and write a fresh Chroma index. Returns the number of pieces."""
    started = time.monotonic()
    parts = pieces()
    vectors = _embed([_labelled(p) for p in parts])
    client = _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:  # noqa: BLE001 - nothing to delete on the first build
        pass
    collection = client.create_collection(COLLECTION, configuration={"hnsw": {"space": "cosine"}},
                                          metadata={"version": version()}, embedding_function=None)
    collection.add(ids=[str(i) for i in range(len(parts))], embeddings=vectors, documents=[p.text for p in parts],
                   metadatas=[{"section": knowledge.SECTIONS[p.section][0]} for p in parts])
    logger.info("knowledge base index built: %d pieces, version %s, %d ms",
                len(parts), version(), int((time.monotonic() - started) * 1000))
    return len(parts)


def _open() -> None:
    """Open the index (building it if it is missing or from another guide), load both models."""
    global _collection, _words
    collection = None
    try:
        collection = _client().get_collection(COLLECTION, embedding_function=None)
    except Exception:  # noqa: BLE001 - not built yet
        pass
    if collection is None or (collection.metadata or {}).get("version") != version() or collection.count() != len(pieces()):
        logger.info("knowledge base index missing or out of date: building it")
        build()
        collection = _client().get_collection(COLLECTION, embedding_function=None)
    _collection = collection
    _words = _WordIndex(pieces())
    _embed(["warm up"])  # load the models now, not on a visitor's question
    _rerank("warm up", ["warm up"])


async def sync() -> None:
    """Make search ready. Never raises: without search the agent refuses to answer, and says so."""
    global _ready
    if _ready:
        return
    try:
        await asyncio.to_thread(_open)
        _ready = True
        logger.info("knowledge base search ready (version %s, %d pieces)", version(), len(pieces()))
    except Exception as exc:  # noqa: BLE001
        logger.error("knowledge base search unavailable, the agent will not answer: %s: %s",
                     type(exc).__name__, str(exc)[:200])


def ready() -> bool:
    return _ready


# ------------------------------------------------------------------ search

def _scored(query: str) -> list[tuple[float, Piece, bool, bool]]:
    vector = _embed([QUERY_PREFIX + query])[0]
    found = _collection.query(query_embeddings=[vector], n_results=CANDIDATES, include=["distances"])
    by_meaning = [int(i) for i in found["ids"][0]]
    by_words = _words.top(query, CANDIDATES)
    fused: dict[int, float] = {}
    for ranking in (by_meaning, by_words):
        for rank, ordinal in enumerate(ranking, start=1):
            fused[ordinal] = fused.get(ordinal, 0.0) + 1.0 / (RRF_K + rank)
    best = sorted(fused, key=lambda o: -fused[o])[:RERANK_TOP]
    if not best:
        return []
    every = pieces()
    scores = _rerank(query, [_labelled(every[o])[:RERANK_CHARS] for o in best])
    # Evidence: the reranker is sure, or the query names this section's subject and the piece is
    # among the very best hits. Small rerankers score overview questions ("list of modules") low.
    out = []
    for rank, (score, ordinal) in enumerate(zip(scores, best)):
        by_title = rank < TITLE_MATCH_TOP and _words.title_match(query, ordinal)
        out.append((score, every[ordinal], score >= settings.KB_MIN_RERANK or by_title, by_title))
    return sorted(out, key=lambda row: -row[0])


async def scored(query: str) -> list[tuple[float, Piece, bool, bool]]:
    """Every candidate piece, best first: (reranker score, piece, counts as evidence, its section's title matched)."""
    return await asyncio.to_thread(_scored, query)


async def search(query: str) -> list[dict[str, Any]]:
    """The sections that answer this query, best first, each with its full context; [] means no evidence."""
    rows = [row for row in await scored(query) if row[2]]
    # Sections the query names come first (like a table of contents), then by reranker score.
    order = list(dict.fromkeys([p.section for _s, p, _e, t in rows if t] + [p.section for _s, p, _e, _t in rows]))
    chosen = order[: settings.KB_MAX_SECTIONS]
    best = {s: max(score for score, p, _e, _t in rows if p.section == s) for s in chosen}
    matched = {s: {p.block for _s, p, _e, _t in rows if p.section == s} for s in chosen}
    return [{"section": knowledge.SECTIONS[s][0], "content": context(s, matched[s]), "score": round(best[s], 2)}
            for s in chosen]


if __name__ == "__main__" and sys.argv[1:] == ["build"]:
    logging.basicConfig(level=logging.INFO)
    build()
