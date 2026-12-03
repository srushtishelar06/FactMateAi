"""Plain data passed between engine stages. No database or web framework here."""
from dataclasses import dataclass, field

TRUE, FALSE, PARTIAL, UNVERIFIABLE = "TRUE", "FALSE", "PARTIALLY TRUE", "UNVERIFIABLE"
VERDICTS = (TRUE, FALSE, PARTIAL, UNVERIFIABLE)


@dataclass
class SourceDoc:
    url: str
    title: str
    domain: str
    site_type: str
    raw: str
    published_on: str | None = None
    date_basis: str | None = None
    number: int = 0


@dataclass
class EvidenceItem:
    source: SourceDoc
    passage: str
    relevance: float
    group: int = 0
    stance: str = "inconclusive"
    directness: str = "indirect"
    quote: str = ""
    quote_verified: bool = False
    reason: str = ""
    stated_value: str = ""
    context: str = ""
    quality: str = "fair"
    quality_factors: list = field(default_factory=list)


@dataclass
class ConflictPair:
    a: EvidenceItem
    b: EvidenceItem
    kind: str                      # figure | date | fact
    nature: str = "unresolved"     # genuine | context | unresolved
    explanation: str = ""


@dataclass
class ClaimResult:
    text: str
    quote: str = ""
    span: tuple | None = None
    page: int | None = None
    claim_type: str = "other"
    time_sensitive: bool = False
    entities: list = field(default_factory=list)
    queries: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    problem: str = ""              # set when search or analysis failed for this claim
    verdict: str = UNVERIFIABLE
    explanation: str = ""
    correction: str = ""
    uncertainty: str = ""
    confidence: str = "none"
    confidence_factors: list = field(default_factory=list)
    decision_trace: list = field(default_factory=list)


@dataclass
class EngineResult:
    claims: list
    sources: list
    verdict: str
    summary: str
    corrected_text: str = ""
    internal_conflicts: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
