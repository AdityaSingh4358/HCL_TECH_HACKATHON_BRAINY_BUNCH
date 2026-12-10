"""Tests for FR-02 SemanticRetriever and duplicate detection."""

from __future__ import annotations

from uuid import uuid4

import chromadb
from langchain_core.embeddings import Embeddings

from app.config import Settings
from app.dataset_prep import HistoricalTicketRecord
from app.ingest import OfflineIngestionPipeline
from app.retriever import (
    SemanticRetriever,
    cosine_distance_to_similarity,
    extract_error_codes,
)
from app.schemas import SearchFilters, TicketInput
from app.taxonomy import TicketCategory, TicketPriority


class SemanticConceptEmbeddings(Embeddings):
    """Deterministic concept-space embeddings supporting paraphrases and keyword traps."""

    CONCEPTS = (
        ("vpn_tunnel", ("vpn", "tunnel", "ikev2", "remote access", "cannot connect", "stopped working")),
        ("os_patch", ("windows", "update", "patch", "os upgrade")),
        ("adapter_cfg", ("adapter", "nat-t", "registry", "configuration")),
        ("dns_wifi", ("dns", "nxdomain", "wi-fi", "wifi", "driver", "wireless")),
        ("email_outlook", ("outlook", "mailbox", "email", "modern auth")),
        ("printer_hw", ("printer", "fuser", "paper", "toner")),
    )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        vec: list[float] = []
        for _name, keywords in self.CONCEPTS:
            hits = sum(1.0 for kw in keywords if kw in lowered)
            vec.append(hits if hits > 0 else 0.02)
        return vec


def _build_fixture_store() -> tuple[chromadb.ClientAPI, str, SemanticConceptEmbeddings, Settings]:
    client = chromadb.EphemeralClient()
    collection_name = f"ret_test_{uuid4().hex}"
    embedder = SemanticConceptEmbeddings()
    settings = Settings(_env_file=None)

    records = [
        HistoricalTicketRecord(
            ticket_id="HIST-045",
            title="VPN stopped working after Windows update",
            description="Company VPN tunnel fails with Error 809 after Windows 11 patch.",
            symptoms=["Error 809", "IKEv2 timeout"],
            category=TicketCategory.NETWORK,
            subcategory="VPN",
            priority=TicketPriority.MEDIUM,
            application="Company VPN",
            affected_service="Network",
            environment="Windows 11",
            assignment_group="Network Operations",
            root_cause="NAT-T registry key reset by Windows update.",
            resolution="Corrected VPN adapter settings and enabled NAT-T.",
            status="Resolved",
            created_at="2026-11-01T09:00:00Z",
            resolved_at="2026-11-01T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-078",
            title="VPN adapter configuration failure on macOS",
            description="Company VPN tunnel drops during adapter initialization on macOS.",
            symptoms=["Error 809", "Adapter config mismatch"],
            category=TicketCategory.NETWORK,
            subcategory="VPN",
            priority=TicketPriority.MEDIUM,
            application="Company VPN",
            affected_service="Network",
            environment="macOS",
            assignment_group="Network Operations",
            root_cause="Corrupted IKEv2 profile on macOS.",
            resolution="Reinstalled macOS VPN profile.",
            status="Resolved",
            created_at="2026-11-02T09:00:00Z",
            resolved_at="2026-11-02T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-099",
            title="VPN login blocked with Error 691 after AD password update",
            description="Company VPN tunnel fails authentication with Error 691 after password change.",
            symptoms=["Error 691", "RADIUS sync lag"],
            category=TicketCategory.ACCESS_MANAGEMENT,
            subcategory="Password Reset",
            priority=TicketPriority.MEDIUM,
            application="Company VPN",
            affected_service="Network",
            environment="Windows 11",
            assignment_group="Identity & Access",
            root_cause="AD-to-RADIUS password replication lag.",
            resolution="Force RADIUS replication and retry.",
            status="Resolved",
            created_at="2026-11-03T09:00:00Z",
            resolved_at="2026-11-03T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-102",
            title="Wi-Fi driver issue causing wireless disconnect",
            description="Laptop Wi-Fi adapter drops wireless signal intermittently.",
            symptoms=["Wireless disconnect", "Wi-Fi driver error"],
            category=TicketCategory.NETWORK,
            subcategory="Wi-Fi / LAN",
            priority=TicketPriority.LOW,
            application="Intel Wi-Fi",
            affected_service="Corporate Wi-Fi",
            environment="Windows 11",
            assignment_group="Desktop Support",
            root_cause="Stale wireless driver.",
            resolution="Update Wi-Fi driver.",
            status="Resolved",
            created_at="2026-11-04T09:00:00Z",
            resolved_at="2026-11-04T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-019",
            title="Outlook not opening due to corrupted mailbox profile",
            description="Outlook email client crashes before mailbox opens.",
            symptoms=["Outlook crash"],
            category=TicketCategory.EMAIL,
            subcategory="Outlook / Client",
            priority=TicketPriority.MEDIUM,
            application="Microsoft Outlook",
            affected_service="Corporate Email",
            environment="Windows 11",
            assignment_group="Messaging Support",
            root_cause="Damaged OST file.",
            resolution="Recreate Outlook profile.",
            status="Resolved",
            created_at="2026-11-05T09:00:00Z",
            resolved_at="2026-11-05T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-SEC",
            title="Restricted SOC: VPN HSM key rotation after Windows update",
            description="Privileged VPN tunnel Error 809 key rotation.",
            symptoms=["Error 809"],
            category=TicketCategory.SECURITY,
            subcategory="Certificate / TLS",
            priority=TicketPriority.CRITICAL,
            application="Company VPN",
            affected_service="Network",
            environment="Windows 11",
            assignment_group="Security Operations",
            root_cause="HSM intermediate cert compromised.",
            resolution="Rotate HSM keypair.",
            status="Resolved",
            created_at="2026-11-06T09:00:00Z",
            resolved_at="2026-11-06T11:00:00Z",
            access_scope=["restricted-sec"],
        ),
    ]

    ingest = OfflineIngestionPipeline(
        persist_directory=None,
        collection_name=collection_name,
        embeddings=embedder,
        client=client,
    )
    ingest.ingest_records(records)
    return client, collection_name, embedder, settings


def test_cosine_distance_conversion_and_error_code_extraction() -> None:
    assert cosine_distance_to_similarity(0.0) == 1.0
    assert cosine_distance_to_similarity(0.25) == 0.75
    assert cosine_distance_to_similarity(1.5) == 0.0
    codes = extract_error_codes("VPN failed with Error 809 and HTTP 502 on 0xC0000409")
    assert {"809", "502", "0XC0000409"}.issubset(codes)


def test_exact_duplicate_divergent_error_code_different_env_and_acl() -> None:
    client, col, embedder, settings = _build_fixture_store()
    retriever = SemanticRetriever(
        settings=settings, embeddings=embedder, client=client, collection_name=col
    )

    incoming = TicketInput(
        ticket_id="TKT-001",
        title="VPN not connecting after Windows 11 update",
        description="Company VPN tunnel stopped working after OS patch with Error 809.",
        symptoms=["Error 809"],
        application="Company VPN",
        affected_service="Network",
        environment="Windows 11",
    )

    # Deliberately pass a wrong predicted_category="Email" to verify it does NOT exclude Network evidence
    result = retriever.retrieve(
        ticket=incoming,
        access_scope=["internal-it"],
        filters=SearchFilters(top_k=5),
        predicted_category="Email",
    )

    assert result.is_empty is False
    assert result.has_relevant_matches is True
    assert result.filtered_out_by_access_count >= 1
    returned_ids = [m.ticket_id for m in result.matches]
    assert "HIST-SEC" not in returned_ids

    # Exact duplicate HIST-045 ranks #1 with symptoms, resolution, and duplicate flag
    top = result.matches[0]
    assert top.ticket_id == "HIST-045"
    assert top.is_duplicate_candidate is True
    assert top.relation_classification == "potential_duplicate"
    assert "Error 809" in top.symptoms
    assert "Corrected VPN adapter settings" in top.resolution
    assert top.metadata["environment"] == "Windows 11"

    # Windows 11 match outranks macOS match (different environment)
    mac_match = next(m for m in result.matches if m.ticket_id == "HIST-078")
    assert top.similarity_score > mac_match.similarity_score
    assert "different environment" in mac_match.match_reason

    # Misleading keyword match with divergent error code (Error 691 vs Error 809) is NOT duplicate
    err691_match = next(m for m in result.matches if m.ticket_id == "HIST-099")
    assert err691_match.is_duplicate_candidate is False
    assert "divergent error code" in err691_match.match_reason


def test_paraphrased_description_and_environment_filter() -> None:
    client, col, embedder, settings = _build_fixture_store()
    retriever = SemanticRetriever(
        settings=settings, embeddings=embedder, client=client, collection_name=col
    )

    paraphrased = TicketInput(
        ticket_id="TKT-PARA",
        title="Remote access tunnel fails following OS upgrade",
        description="Unable to open remote access tunnel after latest Windows patch.",
        symptoms=["Adapter configuration failure"],
        application="Company VPN",
        affected_service="Network",
        environment="Windows 11",
    )

    res = retriever.retrieve(
        ticket=paraphrased,
        access_scope=["internal-it"],
        filters=SearchFilters(environment="Windows 11", top_k=5),
    )
    assert res.has_relevant_matches is True
    assert all(m.metadata["environment"] == "Windows 11" for m in res.matches)
    assert res.matches[0].ticket_id == "HIST-045"


def test_unrelated_ticket_returns_weak_matches_and_empty_collection_safe() -> None:
    client, col, embedder, settings = _build_fixture_store()
    retriever = SemanticRetriever(
        settings=settings, embeddings=embedder, client=client, collection_name=col
    )

    unrelated = TicketInput(
        ticket_id="TKT-UNREL",
        title="Office printer paper jam and toner low",
        description="Printer fuser jammed on floor 2.",
        symptoms=["Paper jam"],
        application="HP LaserJet",
        affected_service="Office Printing",
        environment="Floor 2",
    )

    weak_res = retriever.retrieve(
        ticket=unrelated,
        access_scope=["internal-it"],
        filters=SearchFilters(top_k=3),
    )
    assert weak_res.is_empty is False
    assert weak_res.has_relevant_matches is False
    assert weak_res.weak_match_only is True
    assert all(not m.is_duplicate_candidate for m in weak_res.matches)
    assert all(m.relation_classification == "weak_match" for m in weak_res.matches)

    # Empty collection check
    empty_retriever = SemanticRetriever(
        settings=settings,
        embeddings=embedder,
        client=chromadb.EphemeralClient(),
        collection_name=f"empty_{uuid4().hex}",
    )
    empty_res = empty_retriever.retrieve(ticket=unrelated, access_scope=["internal-it"])
    assert empty_res.is_empty is True
    assert empty_res.matches == []
    assert empty_res.top_similarity == 0.0
