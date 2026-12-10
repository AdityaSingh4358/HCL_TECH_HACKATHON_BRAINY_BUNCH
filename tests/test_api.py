"""End-to-end FastAPI integration tests across all ResolveIQ AI modules."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import chromadb
import httpx
from fastapi.testclient import TestClient
from groq import RateLimitError
from langchain_core.embeddings import Embeddings

from app.classifier import GroqTicketClassifier, RawClassificationDraft
from app.config import Settings
from app.dataset_prep import HistoricalTicketRecord
from app.ingest import OfflineIngestionPipeline
from app.main import create_app
from app.pipeline import ResolveIQPipeline
from app.rag_pipeline import RagPipeline, RagStructuredLLMOutput
from app.retriever import SemanticRetriever
from app.schemas import EvidenceItem, ResolutionRecommendation
from app.taxonomy import TicketCategory, TicketPriority


class TopicEmbeddings(Embeddings):
    TOPICS = (
        ("vpn", ("vpn", "tunnel", "ikev2", "windows", "update", "adapter", "809")),
        ("dns", ("dns", "nxdomain", "wi-fi", "wifi", "wireless", "corp.internal")),
        ("printer", ("printer", "fuser", "paper", "toner", "laserjet")),
        ("vague", ("something", "broken", "today", "please check")),
    )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def _vec(self, text: str) -> list[float]:
        lowered = text.lower()
        return [sum(1.0 for kw in kws if kw in lowered) or 0.02 for _name, kws in self.TOPICS]


class SequencedFakeLLM:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def invoke(self, messages: Any) -> Any:
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        item = self.responses[idx]
        if isinstance(item, Exception):
            raise item
        return item


def _rate_limit_error() -> RateLimitError:
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp = httpx.Response(429, request=req)
    return RateLimitError("Rate limit exceeded", response=resp, body=None)


def _seed_records() -> list[HistoricalTicketRecord]:
    return [
        HistoricalTicketRecord(
            ticket_id="HIST-045",
            title="VPN connection failure",
            description="Company VPN stopped working after Windows 11 update with Error 809.",
            symptoms=["Error 809", "IKEv2 timeout"],
            category=TicketCategory.NETWORK,
            subcategory="VPN",
            priority=TicketPriority.MEDIUM,
            application="Company VPN",
            affected_service="Network",
            environment="Windows 11",
            assignment_group="Network Operations",
            root_cause="NAT-T registry setting reset by Windows update.",
            resolution="Corrected VPN adapter settings and enabled NAT-T.",
            status="Resolved",
            created_at="2026-11-10T09:00:00Z",
            resolved_at="2026-11-10T11:00:00Z",
            access_scope=["internal-it"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-120",
            title="Corporate wireless DNS lookup failing on Floor 4",
            description="Clients on Floor 4 Wi-Fi cannot resolve internal corp.internal hostnames.",
            symptoms=["NXDOMAIN", "DNS failure"],
            category=TicketCategory.NETWORK,
            subcategory="DNS / Firewall",
            priority=TicketPriority.HIGH,
            application="Internal DNS",
            affected_service="Corporate Wi-Fi",
            environment="Campus Floor 4",
            assignment_group="Network Operations",
            root_cause="Stale DHCP DNS option 006.",
            resolution="Updated DHCP option 006 to active internal DNS servers.",
            status="Resolved",
            created_at="2026-11-12T09:00:00Z",
            resolved_at="2026-11-12T11:00:00Z",
            access_scope=["internal-it", "public"],
        ),
        HistoricalTicketRecord(
            ticket_id="HIST-SEC",
            title="Restricted SOC: VPN HSM key rotation",
            description="Privileged VPN Error 809 key rotation after Windows update.",
            symptoms=["Error 809"],
            category=TicketCategory.SECURITY,
            subcategory="Certificate / TLS",
            priority=TicketPriority.CRITICAL,
            application="Company VPN",
            affected_service="Network",
            environment="Windows 11",
            assignment_group="Security Operations",
            root_cause="Key compromise.",
            resolution="Rotate HSM keypair.",
            status="Resolved",
            created_at="2026-11-14T09:00:00Z",
            resolved_at="2026-11-14T11:00:00Z",
            access_scope=["restricted-sec"],
        ),
    ]


def _build_integrated_client(
    cls_responses: list[Any],
    rag_responses: list[Any],
    api_key: str | None = None,
) -> tuple[TestClient, SequencedFakeLLM, SequencedFakeLLM]:
    settings = Settings(
        _env_file=None,
        GROQ_MODEL="llama-3.3-70b-versatile",
        AI_SERVICE_API_KEY=api_key,
    )
    client = chromadb.EphemeralClient()
    collection_name = f"api_int_{uuid4().hex}"
    embedder = TopicEmbeddings()

    OfflineIngestionPipeline(
        persist_directory=None,
        collection_name=collection_name,
        embeddings=embedder,
        client=client,
    ).ingest_records(_seed_records())

    retriever = SemanticRetriever(
        settings=settings,
        embeddings=embedder,
        client=client,
        collection_name=collection_name,
    )
    cls_llm = SequencedFakeLLM(cls_responses)
    rag_llm = SequencedFakeLLM(rag_responses)

    classifier = GroqTicketClassifier(
        settings=settings,
        structured_llm=cls_llm,
        max_retries=1,
        retry_delay_seconds=0.0,
    )
    rag_pipeline = RagPipeline(
        settings=settings,
        retriever=retriever,
        structured_llm=rag_llm,
        max_retries=1,
        retry_delay_seconds=0.0,
    )
    pipeline = ResolveIQPipeline(
        settings=settings,
        classifier=classifier,
        retriever=retriever,
        rag_pipeline=rag_pipeline,
    )
    app = create_app(pipeline=pipeline, settings=settings)
    return TestClient(app), cls_llm, rag_llm


def test_duplicate_candidate_and_strong_historical_match_on_analyze_routes() -> None:
    cls_resps = [
        RawClassificationDraft(
            category="Network",
            subcategory="VPN",
            business_impact="Individual",
            urgency="Medium",
            priority="Medium",
            llm_self_confidence=0.92,
            reason="Error 809 after Windows 11 update.",
        ),
        RawClassificationDraft(
            category="Network",
            subcategory="DNS / Firewall",
            business_impact="Department",
            urgency="Medium",
            priority="High",
            llm_self_confidence=0.90,
            reason="Internal DNS NXDOMAIN over wireless.",
        ),
    ]
    rag_resps = [
        RagStructuredLLMOutput(
            recommendations=[
                ResolutionRecommendation(
                    steps=["Inspect VPN adapter configuration"],
                    confidence=0.89,
                    evidence=[
                        EvidenceItem(
                            source_ticket_id="HIST-045",
                            excerpt="Corrected VPN adapter settings",
                            reason="Matching symptoms and environment",
                        )
                    ],
                )
            ]
        ),
        RagStructuredLLMOutput(
            recommendations=[
                ResolutionRecommendation(
                    steps=["Check DHCP option 006 DNS servers on wireless VLAN"],
                    confidence=0.86,
                    evidence=[
                        EvidenceItem(
                            source_ticket_id="HIST-120",
                            excerpt="Updated DHCP option 006 to active internal DNS servers",
                            reason="Matches corporate wireless NXDOMAIN failure",
                        )
                    ],
                )
            ]
        ),
    ]
    client, _cls_llm, _rag_llm = _build_integrated_client(cls_resps, rag_resps)

    with client:
        assert client.get("/health").status_code == 200
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
        assert ready.json()["indexed_documents"] == 3

        # 1. Duplicate candidate on POST /analyze
        dup_resp = client.post(
            "/analyze",
            json={
                "ticket_id": "TKT-001",
                "title": "VPN not connecting",
                "description": "VPN stopped working after Windows update",
                "symptoms": ["Error 809"],
                "application": "Company VPN",
                "affected_service": "Network",
                "environment": "Windows 11",
                "business_impact": "Unable to access internal services",
                "access_scope": ["internal-it"],
            },
        )
        assert dup_resp.status_code == 200
        body = dup_resp.json()
        assert body["ticket_id"] == "TKT-001"
        assert body["classification"]["category"] == "Network"
        assert body["classification"]["subcategory"] == "VPN"
        assert body["classification"]["priority"] == "Medium"
        assert body["similar_tickets"][0]["ticket_id"] == "HIST-045"
        assert body["similar_tickets"][0]["is_duplicate_candidate"] is True
        assert all(m["ticket_id"] != "HIST-SEC" for m in body["similar_tickets"])
        assert body["recommendations"][0]["recommendation_id"] == "REC-001"
        assert body["recommendations"][0]["evidence"][0]["source_ticket_id"] == "HIST-045"
        assert body["requires_human_review"] is False
        assert body["analyst_oversight_required"] is True
        assert body["escalation_reason"] is None
        assert body["model_version"] == "llama-3.3-70b-versatile"
        assert body["pipeline_version"] == "1.0"

        # 2. Strong non-duplicate historical match (different environment -> not flagged duplicate)
        strong_resp = client.post(
            "/api/v1/analyze",
            json={
                "ticket_id": "TKT-002",
                "title": "Laptops on Wi-Fi cannot resolve internal corp.internal sites",
                "description": "Wireless users see NXDOMAIN for corp.internal while internet works.",
                "symptoms": ["NXDOMAIN"],
                "application": "Internal DNS",
                "affected_service": "Corporate Wi-Fi",
                "environment": "Branch Office",
                "access_scope": ["internal-it"],
            },
        )
        assert strong_resp.status_code == 200
        s_body = strong_resp.json()
        assert s_body["similar_tickets"][0]["ticket_id"] == "HIST-120"
        assert s_body["recommendations"][0]["evidence"][0]["source_ticket_id"] == "HIST-120"
        assert s_body["requires_human_review"] is False


def test_ambiguous_and_insufficient_evidence_incidents_escalate() -> None:
    cls_resps = [
        RawClassificationDraft(
            category="Software",
            subcategory="Application Error",
            business_impact="Individual",
            urgency="Low",
            priority="Low",
            llm_self_confidence=0.95,
            reason="Vague ticket.",
            is_ambiguous=True,
            missing_details=["application name", "error message"],
        ),
        RawClassificationDraft(
            category="Hardware",
            subcategory="Peripheral",
            business_impact="Individual",
            urgency="Low",
            priority="Low",
            llm_self_confidence=0.88,
            reason="Printer hardware jam.",
        ),
    ]
    rag_resps = [RagStructuredLLMOutput(recommendations=[])]
    client, _cls_llm, rag_llm = _build_integrated_client(cls_resps, rag_resps)

    with client:
        # 1. Ambiguous incident -> low classification confidence -> requires_human_review=True
        amb_resp = client.post(
            "/analyze",
            json={
                "ticket_id": "TKT-AMB",
                "title": "Something is broken",
                "description": "Not working today, please check.",
                "access_scope": ["internal-it"],
            },
        )
        assert amb_resp.status_code == 200
        amb = amb_resp.json()
        assert amb["requires_human_review"] is True
        assert amb["escalation_reason"] is not None
        assert amb["recommendations"] == []

        # 2. Insufficient evidence (printer ticket) -> skips RAG LLM call and escalates
        insuff_resp = client.post(
            "/analyze",
            json={
                "ticket_id": "TKT-INSUFF",
                "title": "Floor 2 printer paper jam",
                "description": "HP LaserJet fuser error and toner empty.",
                "symptoms": ["Paper jam"],
                "application": "HP LaserJet",
                "affected_service": "Office Printing",
                "environment": "Floor 2",
                "access_scope": ["internal-it"],
            },
        )
        assert insuff_resp.status_code == 200
        ins = insuff_resp.json()
        assert ins["requires_human_review"] is True
        assert ins["recommendations"] == []
        assert ins["escalation_reason"] is not None
        assert rag_llm.calls == 0


def test_backend_auth_validation_and_service_failures() -> None:
    client, _cls_llm, _rag_llm = _build_integrated_client(
        [_rate_limit_error(), _rate_limit_error()],
        [_rate_limit_error(), _rate_limit_error()],
        api_key="super-secret-express-token",
    )

    with client:
        # Missing/wrong X-API-Key -> 401 UNAUTHORIZED
        unauth = client.post(
            "/analyze",
            json={
                "ticket_id": "TKT-1",
                "title": "VPN issue",
                "description": "VPN Error 809 after Windows update",
            },
        )
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "UNAUTHORIZED"

        # Empty access_scope rejected with 422 INVALID_INPUT
        bad_scope = client.post(
            "/analyze",
            headers={"X-API-Key": "super-secret-express-token"},
            json={
                "ticket_id": "TKT-1",
                "title": "VPN issue",
                "description": "VPN Error 809",
                "access_scope": [],
            },
        )
        assert bad_scope.status_code == 422
        assert bad_scope.json()["error"]["code"] == "INVALID_INPUT"

        # Groq RateLimitError -> safe escalation with zero fabricated recommendations
        rl_resp = client.post(
            "/analyze",
            headers={"Authorization": "Bearer super-secret-express-token"},
            json={
                "ticket_id": "TKT-RL",
                "title": "VPN not connecting",
                "description": "VPN stopped working after Windows update with Error 809.",
                "symptoms": ["Error 809"],
                "application": "Company VPN",
                "affected_service": "Network",
                "environment": "Windows 11",
                "access_scope": ["internal-it"],
            },
        )
        assert rl_resp.status_code == 200
        rl_body = rl_resp.json()
        assert rl_body["requires_human_review"] is True
        assert rl_body["recommendations"] == []
        assert rl_body["recommendation_confidence"] == 0.0
        assert "RateLimitError" in (rl_body["escalation_reason"] or "")

        # Vector DB failure -> 503 VECTOR_STORE_UNAVAILABLE (never fabricates response)
        pipeline: ResolveIQPipeline = client.app.state.pipeline

        def _broken_retrieve(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("Chroma connection refused")

        pipeline._retriever.retrieve = _broken_retrieve  # type: ignore[method-assign]
        pipeline._retriever._collection.count = lambda: (_ for _ in ()).throw(RuntimeError("down"))  # type: ignore[method-assign]

        vdb_fail = client.post(
            "/analyze",
            headers={"X-API-Key": "super-secret-express-token"},
            json={
                "ticket_id": "TKT-DBFAIL",
                "title": "VPN not connecting",
                "description": "VPN Error 809 after Windows update.",
                "access_scope": ["internal-it"],
            },
        )
        assert vdb_fail.status_code == 503
        assert vdb_fail.json()["error"]["code"] == "VECTOR_STORE_UNAVAILABLE"

        ready_down = client.get("/ready")
        assert ready_down.status_code == 503
        assert ready_down.json()["error"]["code"] == "SERVICE_NOT_READY"
