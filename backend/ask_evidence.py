"""Request scope and per-provider results for knowledge answers."""

from __future__ import annotations

from dataclasses import dataclass, field

from .ask_prompt import MCP_SOURCE_LABELS
from .ask_routing import AskSourceRoute


@dataclass(frozen=True)
class ResearchScope:
    route: AskSourceRoute
    original_question: str
    model: str
    request_id: str | None
    skill_id: str | None
    strategy: dict
    classification: dict
    scoped_ids: list[int]
    case_search: bool
    is_meta: bool
    is_casual: bool

    @property
    def forced_case_search(self) -> bool:
        return bool(self.case_search) and not self.is_meta and not self.is_casual

    @property
    def mcp_only(self) -> bool:
        return bool(self.route.selected_mcp_sources)

    @property
    def effective_mcp_sources(self) -> set[str]:
        return self.route.auto_mcp_sources | self.route.selected_mcp_sources

    @property
    def local_only(self) -> bool:
        return self.route.source_mode == "local_only"

    @property
    def public_web_case_mode(self) -> bool:
        return self.route.source_mode == "public_web_cases"


@dataclass
class LocalEvidence:
    sources: list
    relevant_articles: list
    context_parts: list
    article_context_text: str
    kb_overview_text: str
    coverage_notes: list[str]
    research_trace: list[str]
    knowledge_context_citations: list = field(default_factory=list)
    knowledge_context_text: str = ""
    mcp_extra_context: str = ""


def _source_fields() -> dict[str, str]:
    return dict.fromkeys(MCP_SOURCE_LABELS, "")


@dataclass
class ExternalEvidence:
    contexts: dict[str, str] = field(default_factory=_source_fields)
    errors: dict[str, str] = field(default_factory=_source_fields)
    national_law_sources: list = field(default_factory=list)
    quark_drive_result: dict = field(default_factory=dict)
    gongbao_exact_hit: bool = False
    uses_case_mcp: bool = False
    uses_public_cases: bool = False
    qcc_history_dependency: bool = False
    qcc_executive_dependency: bool = False

    def record(self, source: str, context: str, error: str) -> None:
        self.contexts[source] = context
        self.errors[source] = error

    def status_fields(self) -> dict:
        """The historic JSON prefix for the Aluris source is case_library."""
        fields = {}
        for source, context in self.contexts.items():
            prefix = "case_library" if source == "aluris" else source
            fields[prefix + "_used"] = bool(context)
            fields[prefix + "_error"] = self.errors[source] or None
        return fields
