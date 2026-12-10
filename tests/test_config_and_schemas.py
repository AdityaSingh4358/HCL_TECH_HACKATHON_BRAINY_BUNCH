"""Tests for configuration, taxonomy, and Pydantic contract schemas."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.schemas import AnalyzeTicketRequest, TicketInput
from app.taxonomy import (
    TicketCategory,
    TicketPriority,
    format_taxonomy_for_prompt,
    is_valid_subcategory,
    normalize_subcategory,
)


def test_settings_defaults_and_configurable_groq_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_MODEL", "llama-3.1-8b-instant")
    monkeypatch.setenv("GROQ_API_KEY", "test-secret-key")
    settings = Settings(_env_file=None)

    assert settings.groq_model == "llama-3.1-8b-instant"
    assert settings.pipeline_version == "1.0"
    assert settings.embedding_model == "sentence-transformers/all-MiniLM-L6-v2"
    assert settings.has_groq_api_key() is True
    assert settings.get_groq_api_key() == "test-secret-key"
    assert "test-secret-key" not in repr(settings)


def test_settings_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    settings = Settings(_env_file=None)
    assert settings.has_groq_api_key() is False
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        settings.get_groq_api_key()


def test_taxonomy_validation_and_normalization() -> None:
    assert is_valid_subcategory(TicketCategory.NETWORK, "VPN")
    assert not is_valid_subcategory(TicketCategory.NETWORK, "NonExistent")
    assert normalize_subcategory(TicketCategory.NETWORK, "vpn") == "VPN"
    assert normalize_subcategory(TicketCategory.OTHER, "unknown") == "Other"
    prompt_text = format_taxonomy_for_prompt()
    assert TicketCategory.NETWORK.value in prompt_text
    assert TicketPriority.MEDIUM.value in prompt_text


def test_flat_express_analyze_ticket_request_and_defaults() -> None:
    req = AnalyzeTicketRequest(
        ticket_id=" TKT-001 ",
        title=" VPN not connecting ",
        description=" VPN stopped working after Windows update ",
        symptoms=[" Error 809 ", " "],
        application="Company VPN",
        affected_service="Network",
        environment="Windows 11",
        business_impact="Unable to access internal services",
        access_scope=["internal-it"],
    )
    ticket = req.to_ticket_input()
    assert ticket.ticket_id == "TKT-001"
    assert ticket.title == "VPN not connecting"
    assert ticket.symptoms == ["Error 809"]
    assert ticket.business_impact == "Unable to access internal services"
    assert req.effective_access_context().allowed_access_tiers == ["internal-it"]
    assert req.filters.top_k == 5


def test_blank_ticket_title_rejected() -> None:
    with pytest.raises(ValidationError):
        TicketInput(ticket_id="TKT-002", title="   ", description="Valid desc")
    with pytest.raises(ValidationError):
        AnalyzeTicketRequest(ticket_id="TKT-002", title="   ", description="Valid desc")
