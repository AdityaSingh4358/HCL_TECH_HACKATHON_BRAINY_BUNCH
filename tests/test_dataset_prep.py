"""Dataset preparation, preprocessing, redaction, and separation validation tests."""

import json
from pathlib import Path

import pytest

from app.dataset_prep import (
    EvaluationTicketRecord,
    HistoricalTicketRecord,
    preprocess_historical_records,
    redact_sensitive_info,
    validate_dataset_separation,
)
from app.taxonomy import (
    BusinessImpact,
    TicketCategory,
    TicketPriority,
    TicketUrgency,
    compute_priority,
)

REQUIRED_CATEGORIES = {
    "Network",
    "Hardware",
    "Software",
    "Access Management",
    "Email",
    "Database",
    "Security",
}

REQUIRED_HISTORICAL_FIELDS = {
    "ticket_id",
    "title",
    "description",
    "symptoms",
    "category",
    "subcategory",
    "priority",
    "application",
    "affected_service",
    "environment",
    "assignment_group",
    "root_cause",
    "resolution",
    "status",
    "created_at",
    "resolved_at",
    "access_scope",
}


def test_historical_dataset_schema_diversity_and_categories() -> None:
    raw = json.loads(Path("data/historical_tickets.json").read_text(encoding="utf-8"))
    assert raw["dataset_metadata"]["is_synthetic"] is True
    tickets = [HistoricalTicketRecord.model_validate(item) for item in raw["tickets"]]
    assert 190 <= len(tickets) <= 220

    raw_dicts = raw["tickets"]
    for item in raw_dicts:
        assert REQUIRED_HISTORICAL_FIELDS.issubset(item.keys())

    categories_present = {t.category.value for t in tickets}
    assert REQUIRED_CATEGORIES.issubset(categories_present)

    relations = {t.incident_relation_type for t in tickets}
    assert {"canonical", "duplicate", "semantically_similar", "shared_symptom_diff_root_cause"}.issubset(
        relations
    )
    assert any("restricted-sec" in t.access_scope for t in tickets)
    assert len({t.ticket_id for t in tickets}) == len(tickets)


def test_evaluation_dataset_size_labels_and_zero_leakage() -> None:
    hist_raw = json.loads(Path("data/historical_tickets.json").read_text(encoding="utf-8"))
    eval_raw = json.loads(Path("data/evaluation_tickets.json").read_text(encoding="utf-8"))

    historical = [HistoricalTicketRecord.model_validate(item) for item in hist_raw["tickets"]]
    evaluation = [
        EvaluationTicketRecord.model_validate(item) for item in eval_raw["evaluation_tickets"]
    ]

    assert 30 <= len(evaluation) <= 50
    validate_dataset_separation(historical, evaluation)

    assert any(e.insufficient_evidence for e in evaluation)
    assert any(e.expected_duplicate_ids for e in evaluation)
    assert any(e.case_type == "symptom_diff_root_cause" for e in evaluation)
    assert any(e.case_type == "access_restricted" for e in evaluation)
    assert all(e.label_provenance == "synthetic_ground_truth" for e in evaluation)


def test_preprocessing_cleans_redacts_normalizes_and_deduplicates() -> None:
    raw_records = [
        {
            "ticket_id": "HIST-T1",
            "title": "  <b>VPN login failure</b>  ",
            "description": "User alice@example.com phone 555-123-4567 used password=secret123 and token gsk_1234567890abcdef",
            "symptoms": "Error 809, Error 809,  Timeout ",
            "category": "Infrastructure & Network",
            "subcategory": "vpn",
            "business_impact": "Department",
            "urgency": "High",
            "resolution": "Reset adapter &lt;ok&gt;",
            "created_at": "2026-11-01T10:00:00Z",
            "resolved_at": "2026-11-01T08:00:00Z",  # earlier than created_at -> repaired
        },
        {
            # Duplicate ticket_id -> dropped
            "ticket_id": "HIST-T1",
            "title": "Duplicate",
            "description": "Duplicate desc",
            "resolution": "Done",
        },
        {
            # Missing mandatory resolution -> rejected
            "ticket_id": "HIST-BAD",
            "title": "Missing resolution",
            "description": "Desc",
            "resolution": "   ",
        },
    ]

    cleaned, report = preprocess_historical_records(raw_records)
    assert report.total_input_records == 3
    assert report.cleaned_records == 1
    assert report.duplicate_ids_removed == 1
    assert report.rejected_records == 1
    assert report.pii_redactions_applied >= 4
    assert report.missing_fields_filled >= 1

    rec = cleaned[0]
    assert rec.title == "VPN login failure"
    assert "[REDACTED_EMAIL]" in rec.description
    assert "[REDACTED_PHONE]" in rec.description
    assert "password=[REDACTED]" in rec.description
    assert "[REDACTED_SECRET]" in rec.description
    assert rec.category == TicketCategory.NETWORK
    assert rec.subcategory == "VPN"
    assert rec.priority == TicketPriority.CRITICAL
    assert rec.symptoms == ["Error 809", "Timeout"]
    assert rec.resolved_at >= rec.created_at


def test_redact_and_priority_matrix_rules() -> None:
    text, count = redact_sensitive_info("SSN 123-45-6789 email bob@corp.com")
    assert count == 2
    assert "[REDACTED_ID]" in text
    assert "[REDACTED_EMAIL]" in text

    assert compute_priority(BusinessImpact.ENTERPRISE, TicketUrgency.MEDIUM) == TicketPriority.CRITICAL
    assert compute_priority(BusinessImpact.DEPARTMENT, TicketUrgency.LOW) == TicketPriority.MEDIUM
    assert compute_priority(BusinessImpact.INDIVIDUAL, TicketUrgency.LOW) == TicketPriority.LOW


def test_validate_dataset_separation_rejects_overlap() -> None:
    hist, evals = preprocess_historical_records(
        [
            {
                "ticket_id": "HIST-0001",
                "title": "Sample issue",
                "description": "Sample desc",
                "resolution": "Sample fix",
            }
        ]
    )
    bad_eval = EvaluationTicketRecord(
        ticket_id="HIST-0001",
        title="New title",
        description="New desc",
        business_impact="Individual",
        urgency="Low",
        expected_category=TicketCategory.OTHER,
        expected_subcategory="Other",
        expected_priority=TicketPriority.LOW,
        case_type="insufficient_evidence",
        insufficient_evidence=True,
    )
    with pytest.raises(ValueError, match="found in historical index"):
        validate_dataset_separation(hist, [bad_eval])
