"""FR-02 duplicate detection and historical similarity ranking."""

from __future__ import annotations

from typing import Sequence

from app.schemas import RetrievedDocument, SimilarTicketMatch, TicketInput


def _make_excerpt(doc: RetrievedDocument, max_chars: int = 280) -> str:
    text = (doc.resolution_text or doc.document_text).strip().replace("\n", " ")
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def _compute_alignment_score(
    ticket: TicketInput | None,
    doc: RetrievedDocument,
) -> tuple[float, list[str]]:
    """Compute a small metadata alignment bonus and explain matching signals."""
    if ticket is None:
        return doc.similarity_score, [f"Semantic similarity {doc.similarity_score:.2f}"]

    reasons = [f"Semantic similarity {doc.similarity_score:.2f}"]
    bonus = 0.0

    if (
        ticket.application
        and doc.application
        and ticket.application.strip().lower() == doc.application.strip().lower()
    ):
        bonus += 0.04
        reasons.append(f"matching application ({doc.application})")

    if (
        ticket.affected_service
        and doc.affected_service
        and ticket.affected_service.strip().lower() == doc.affected_service.strip().lower()
    ):
        bonus += 0.04
        reasons.append(f"matching service ({doc.affected_service})")

    if (
        ticket.environment
        and doc.environment
        and ticket.environment.strip().lower() == doc.environment.strip().lower()
    ):
        bonus += 0.02
        reasons.append(f"matching environment ({doc.environment})")

    combined = min(1.0, round(doc.similarity_score + bonus, 4))
    return combined, reasons


def rank_similar_documents(
    documents: Sequence[RetrievedDocument],
    ticket: TicketInput | None = None,
    duplicate_threshold: float = 0.82,
) -> list[SimilarTicketMatch]:
    """Rank retrieved historical tickets and KB articles and flag duplicate candidates."""
    matches: list[SimilarTicketMatch] = []

    for doc in documents:
        score, reasons = _compute_alignment_score(ticket, doc)
        is_duplicate = (
            doc.source_type == "historical_ticket" and score >= duplicate_threshold
        )
        if is_duplicate:
            reasons.append("exceeds duplicate similarity threshold")

        matches.append(
            SimilarTicketMatch(
                ticket_id=doc.source_id,
                title=doc.title,
                similarity=score,
                is_duplicate_candidate=is_duplicate,
                source_type=doc.source_type,
                affected_service=doc.affected_service,
                application=doc.application,
                status=doc.status,
                environment=doc.environment,
                assignment_group=doc.assignment_group,
                resolved_at=doc.resolved_at,
                excerpt=_make_excerpt(doc),
                match_reason="; ".join(reasons) + ".",
            )
        )

    matches.sort(
        key=lambda item: (item.is_duplicate_candidate, item.similarity),
        reverse=True,
    )
    return matches
