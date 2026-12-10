"""Tests for duplicate detection and similarity ranking."""

from app.duplicate_detector import rank_similar_documents
from app.schemas import RetrievedDocument, TicketInput


def test_rank_similar_documents_flags_duplicates_for_historical_tickets_only() -> None:
    ticket = TicketInput(
        ticket_id="TKT-001",
        title="VPN not connecting",
        description="Company VPN gives Error 809",
        affected_service="Network",
        application="Company VPN",
        environment="Windows 11",
    )
    docs = [
        RetrievedDocument(
            source_id="KB-001",
            source_type="knowledge_article",
            title="VPN Error 809 Troubleshooting Guide",
            document_text="Guide for Error 809",
            resolution_text="Check VPN adapter configuration.",
            similarity_score=0.90,
            application="Company VPN",
        ),
        RetrievedDocument(
            source_id="HIST-045",
            source_type="historical_ticket",
            title="VPN connection failure",
            document_text="User got Error 809",
            resolution_text="Corrected VPN adapter settings.",
            similarity_score=0.80,
            affected_service="Network",
            application="Company VPN",
            environment="Windows 11",
        ),
        RetrievedDocument(
            source_id="HIST-099",
            source_type="historical_ticket",
            title="Unrelated printer paper jam",
            document_text="Printer jammed",
            resolution_text="Clear tray 2",
            similarity_score=0.25,
        ),
    ]

    ranked = rank_similar_documents(docs, ticket=ticket, duplicate_threshold=0.82)
    assert len(ranked) == 3
    assert ranked[0].ticket_id == "HIST-045"
    assert ranked[0].is_duplicate_candidate is True
    assert ranked[0].similarity >= 0.88
    assert "matching application" in ranked[0].match_reason
    kb_item = next(r for r in ranked if r.ticket_id == "KB-001")
    assert kb_item.is_duplicate_candidate is False
    assert ranked[-1].ticket_id == "HIST-099"
    assert ranked[-1].is_duplicate_candidate is False
