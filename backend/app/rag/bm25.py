"""BM25 keyword retrieval using PostgreSQL full-text search on document_chunks.

PMP Phase 6 deliverable: BM25 / keyword retrieval.

PostgreSQL's built-in full-text search provides BM25-ranked keyword search
via tsvector/tsquery. We store per-chunk text in the document_chunks table
with a precomputed search_vector column (populated at ingestion time).

This module is pure over values where possible — the search function itself
needs a database session.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.identity import AuthenticatedIdentity
from app.models.document import Document

#: Maximum number of candidates BM25 will return before hybrid fusion/reranking.
#: Kept separate from the dense retrieval's top_k so the two can be tuned
#: independently. A larger pool gives the fusion/reranker more signal.
BM25_DEFAULT_LIMIT: Final[int] = 20

#: The PostgreSQL full-text search configuration to use.
#: 'english' provides stemming, stop words, etc. for English text.
FTS_CONFIG: Final[str] = "english"


@dataclass(frozen=True, slots=True)
class BM25Candidate:
    """One chunk candidate from BM25 keyword search.

    Attributes:
        document_id: the document the chunk came from.
        filename: the document's display filename.
        chunk_index: the chunk's ordinal within the document.
        page: the 1-based page, or None for formats without pages.
        text: the chunk's content (untrusted tenant data).
        score: the BM25 rank (ts_rank_cd), higher = better match.
    """

    document_id: uuid.UUID
    filename: str
    chunk_index: int
    page: int | None
    text: str
    score: float


#: Words longer than this are dropped from the query: no real term is this long,
#: and an unbounded token is a cheap way to make ``to_tsquery`` do needless work.
MAX_QUERY_TERM_LENGTH: Final[int] = 64

#: At most this many distinct terms reach the database.
MAX_QUERY_TERMS: Final[int] = 32

_WORD = re.compile(r"[^\W_]+", re.UNICODE)

#: The tsquery expression. The question travels as a bound parameter, never as
#: SQL text: interpolating it (even with quotes escaped) let a ``:name`` inside a
#: question be read as a SQLAlchemy bind parameter, and is one escaping rule away
#: from injection.
_TSQUERY_SQL: Final[str] = f"to_tsquery('{FTS_CONFIG}', :tsquery_terms)"


def _tsquery_terms(question: str) -> str:
    """Turn a question into an OR-of-words tsquery string, or ``""`` if none.

    ``websearch_to_tsquery`` (used before) ANDs every word, so a natural question
    only matched chunks containing *all* of its words, filler included:
    "How many days of annual leave do staff get?" missed "Staff accrue twenty-two
    days of annual leave" because of "many" and "get". OR-ing the words and
    letting ``ts_rank_cd`` rank chunks by how many terms they share is what keyword
    retrieval needs here. Stop words are dropped by ``to_tsquery`` itself.

    Only runs of word characters are kept, so the string can contain no tsquery
    operator a user could inject.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for match in _WORD.finditer(question.lower()):
        word = match.group(0)
        if not word or len(word) > MAX_QUERY_TERM_LENGTH or word in seen:
            continue
        seen.add(word)
        terms.append(word)
        if len(terms) == MAX_QUERY_TERMS:
            break
    return " | ".join(terms)


def bm25_search(
    session: Session,
    identity: AuthenticatedIdentity,
    question: str,
    limit: int = BM25_DEFAULT_LIMIT,
) -> list[BM25Candidate]:
    """Search the tenant's documents using PostgreSQL BM25 (full-text search).

    Args:
        session: database session.
        identity: the authenticated caller (supplies tenant_id and role).
        question: the user's question.
        limit: maximum number of candidates to return.

    Returns:
        List of BM25Candidate, ranked by BM25 score (highest first).

    Note:
        Only chunks from documents with status=READY are searched.
        Role filtering is applied via the document's allowed_roles column.
    """
    terms = _tsquery_terms(question)
    if not terms:
        return []
    tsquery = _TSQUERY_SQL

    # Query: join document_chunks with documents to get filename and apply
    # tenant/role/document status filters.
    # Uses ts_rank_cd (cover density ranking) for BM25-like scoring.
    query = text(
        f"""
        SELECT
            dc.document_id,
            d.filename,
            dc.chunk_index,
            dc.page,
            dc.text,
            ts_rank_cd(to_tsvector('{FTS_CONFIG}', dc.search_vector), {tsquery}) AS rank
        FROM document_chunks dc
        JOIN documents d ON d.id = dc.document_id
        WHERE dc.tenant_id = :tenant_id
          AND d.status = 'ready'
          AND to_tsvector('{FTS_CONFIG}', dc.search_vector) @@ {tsquery}
        ORDER BY rank DESC
        LIMIT :limit
        """
    )

    rows = session.execute(
        query,
        {"tenant_id": str(identity.tenant_id), "limit": limit, "tsquery_terms": terms},
    ).fetchall()

    candidates: list[BM25Candidate] = []
    for row in rows:
        # Role filtering - check the document's allowed_roles
        # We need to load the document to check role_may_view
        # For efficiency, we could join allowed_roles, but the JSON column
        # makes it verbose. Since limit is small, we'll filter in Python.
        doc = session.get(Document, row.document_id)
        if doc is None:
            continue
        if not doc.role_may_view(identity.role):
            continue

        candidates.append(
            BM25Candidate(
                document_id=row.document_id,
                filename=row.filename,
                chunk_index=row.chunk_index,
                page=row.page,
                text=row.text,
                score=float(row.rank),
            )
        )

    return candidates


def bm25_search_ids(
    session: Session,
    identity: AuthenticatedIdentity,
    question: str,
    limit: int = BM25_DEFAULT_LIMIT,
) -> list[tuple[uuid.UUID, int, float]]:
    """Lightweight BM25 search returning only (document_id, chunk_index, score).

    Used by hybrid retrieval to avoid loading full text when we just need
    to merge scores. The full text is loaded later from Qdrant or the DB.

    Returns empty list if the database doesn't support full-text search
    (e.g., SQLite in tests) or if any error occurs.
    """
    terms = _tsquery_terms(question)
    if not terms:
        return []
    tsquery = _TSQUERY_SQL

    query = text(
        f"""
        SELECT
            dc.document_id,
            dc.chunk_index,
            ts_rank_cd(to_tsvector('{FTS_CONFIG}', dc.search_vector), {tsquery}) AS rank
        FROM document_chunks dc
        JOIN documents d ON d.id = dc.document_id
        WHERE dc.tenant_id = :tenant_id
          AND d.status = 'ready'
          AND to_tsvector('{FTS_CONFIG}', dc.search_vector) @@ {tsquery}
        ORDER BY rank DESC
        LIMIT :limit
        """
    )

    try:
        rows = session.execute(
            query,
            {"tenant_id": str(identity.tenant_id), "limit": limit, "tsquery_terms": terms},
        ).fetchall()
    except SQLAlchemyError:
        # Database doesn't support the required functions (e.g., SQLite)
        # or any other error - return empty to fall back to dense-only
        return []

    results: list[tuple[uuid.UUID, int, float]] = []
    for row in rows:
        doc = session.get(Document, row.document_id)
        if doc is None or not doc.role_may_view(identity.role):
            continue
        results.append((row.document_id, row.chunk_index, float(row.rank)))

    return results