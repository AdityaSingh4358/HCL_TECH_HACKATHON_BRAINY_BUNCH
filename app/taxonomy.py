"""Predefined enterprise IT taxonomy and impact/urgency priority rules."""

from enum import Enum


class TicketCategory(str, Enum):
    """Top-level ticket classification categories."""

    NETWORK = "Network"
    HARDWARE = "Hardware"
    SOFTWARE = "Software"
    ACCESS_MANAGEMENT = "Access Management"
    EMAIL = "Email"
    DATABASE = "Database"
    SECURITY = "Security"
    OTHER = "Other"


class TicketPriority(str, Enum):
    """ITSM priority levels derived from business impact and urgency."""

    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class BusinessImpact(str, Enum):
    """Scope of operational disruption."""

    ENTERPRISE = "Enterprise"
    DEPARTMENT = "Department"
    INDIVIDUAL = "Individual"


class TicketUrgency(str, Enum):
    """Time sensitivity of restoration."""

    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


# Standard ITSM Impact x Urgency Priority Matrix:
# - Enterprise + High/Medium -> Critical; Enterprise + Low -> High
# - Department + High -> Critical; Department + Medium -> High; Department + Low -> Medium
# - Individual + High -> High; Individual + Medium -> Medium; Individual + Low -> Low
PRIORITY_MATRIX: dict[tuple[BusinessImpact, TicketUrgency], TicketPriority] = {
    (BusinessImpact.ENTERPRISE, TicketUrgency.HIGH): TicketPriority.CRITICAL,
    (BusinessImpact.ENTERPRISE, TicketUrgency.MEDIUM): TicketPriority.CRITICAL,
    (BusinessImpact.ENTERPRISE, TicketUrgency.LOW): TicketPriority.HIGH,
    (BusinessImpact.DEPARTMENT, TicketUrgency.HIGH): TicketPriority.CRITICAL,
    (BusinessImpact.DEPARTMENT, TicketUrgency.MEDIUM): TicketPriority.HIGH,
    (BusinessImpact.DEPARTMENT, TicketUrgency.LOW): TicketPriority.MEDIUM,
    (BusinessImpact.INDIVIDUAL, TicketUrgency.HIGH): TicketPriority.HIGH,
    (BusinessImpact.INDIVIDUAL, TicketUrgency.MEDIUM): TicketPriority.MEDIUM,
    (BusinessImpact.INDIVIDUAL, TicketUrgency.LOW): TicketPriority.LOW,
}

TAXONOMY_SUBCATEGORIES: dict[TicketCategory, tuple[str, ...]] = {
    TicketCategory.NETWORK: (
        "VPN",
        "DNS / Firewall",
        "Wi-Fi / LAN",
        "Routing / Switching",
        "Network Latency",
    ),
    TicketCategory.HARDWARE: (
        "Workstation",
        "Storage / Disk",
        "Peripheral",
        "OS / Driver",
        "Power / Docking",
    ),
    TicketCategory.SOFTWARE: (
        "Application Error",
        "Performance",
        "Deployment / Config",
        "Integration",
        "License / Install",
    ),
    TicketCategory.ACCESS_MANAGEMENT: (
        "Password Reset",
        "MFA",
        "Account Lockout",
        "Role / Permissions",
        "SSO",
    ),
    TicketCategory.EMAIL: (
        "Outlook / Client",
        "Mail Delivery",
        "Calendar / Sync",
        "Distribution List",
        "Mailbox Quota",
    ),
    TicketCategory.DATABASE: (
        "Connection Pool",
        "Query Performance",
        "Replication / Backup",
        "Schema / Migration",
        "Locking / Deadlock",
    ),
    TicketCategory.SECURITY: (
        "Endpoint Alert",
        "Certificate / TLS",
        "Phishing / Suspicious",
        "Vulnerability / Patch",
        "Privileged Access",
    ),
    TicketCategory.OTHER: (
        "General Inquiry",
        "Other",
    ),
}

_CATEGORY_ALIASES: dict[str, TicketCategory] = {
    "network": TicketCategory.NETWORK,
    "infrastructure & network": TicketCategory.NETWORK,
    "hardware": TicketCategory.HARDWARE,
    "hardware & endpoint": TicketCategory.HARDWARE,
    "software": TicketCategory.SOFTWARE,
    "application": TicketCategory.SOFTWARE,
    "configuration": TicketCategory.SOFTWARE,
    "configuration & provisioning": TicketCategory.SOFTWARE,
    "access management": TicketCategory.ACCESS_MANAGEMENT,
    "access & identity": TicketCategory.ACCESS_MANAGEMENT,
    "identity & access": TicketCategory.ACCESS_MANAGEMENT,
    "iam": TicketCategory.ACCESS_MANAGEMENT,
    "email": TicketCategory.EMAIL,
    "messaging": TicketCategory.EMAIL,
    "database": TicketCategory.DATABASE,
    "db": TicketCategory.DATABASE,
    "security": TicketCategory.SECURITY,
    "infosec": TicketCategory.SECURITY,
    "other": TicketCategory.OTHER,
}

_PRIORITY_ALIASES: dict[str, TicketPriority] = {
    "critical": TicketPriority.CRITICAL,
    "p1": TicketPriority.CRITICAL,
    "p1 - critical": TicketPriority.CRITICAL,
    "high": TicketPriority.HIGH,
    "p2": TicketPriority.HIGH,
    "p2 - high": TicketPriority.HIGH,
    "medium": TicketPriority.MEDIUM,
    "p3": TicketPriority.MEDIUM,
    "p3 - medium": TicketPriority.MEDIUM,
    "low": TicketPriority.LOW,
    "p4": TicketPriority.LOW,
    "p4 - low": TicketPriority.LOW,
}


def compute_priority(impact: BusinessImpact, urgency: TicketUrgency) -> TicketPriority:
    """Determine ticket priority deterministically from business impact and urgency."""
    return PRIORITY_MATRIX[(impact, urgency)]


def normalize_category(raw_category: str | None) -> TicketCategory:
    """Map raw/alias category labels into the canonical TicketCategory enum."""
    if not raw_category:
        return TicketCategory.OTHER
    cleaned = raw_category.strip().lower()
    return _CATEGORY_ALIASES.get(cleaned, TicketCategory.OTHER)


def normalize_priority(raw_priority: str | None) -> TicketPriority:
    """Map raw/alias priority labels into the canonical TicketPriority enum."""
    if not raw_priority:
        return TicketPriority.MEDIUM
    cleaned = raw_priority.strip().lower()
    return _PRIORITY_ALIASES.get(cleaned, TicketPriority.MEDIUM)


def is_valid_subcategory(category: TicketCategory, subcategory: str) -> bool:
    """Return True if subcategory belongs to the given category."""
    allowed = TAXONOMY_SUBCATEGORIES.get(category, ())
    return subcategory in allowed


def normalize_subcategory(category: TicketCategory, subcategory: str) -> str:
    """Match a subcategory case-insensitively within a category, else return fallback."""
    cleaned = subcategory.strip()
    allowed = TAXONOMY_SUBCATEGORIES.get(category, ())
    for item in allowed:
        if item.lower() == cleaned.lower():
            return item
    return allowed[-1] if allowed else "Other"


def format_taxonomy_for_prompt() -> str:
    """Format categories, subcategories, and priority rules for LLM prompt instructions."""
    lines = ["Allowed Categories and Subcategories:"]
    for category, subs in TAXONOMY_SUBCATEGORIES.items():
        if category == TicketCategory.OTHER:
            continue
        lines.append(f"- {category.value}: {', '.join(subs)}")
    lines.append(f"- {TicketCategory.OTHER.value}: {', '.join(TAXONOMY_SUBCATEGORIES[TicketCategory.OTHER])}")
    lines.append("")
    lines.append(
        "Allowed Priorities (by Business Impact x Urgency): "
        + ", ".join(priority.value for priority in TicketPriority)
    )
    return "\n".join(lines)
