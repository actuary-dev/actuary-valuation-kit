"""HTTP tool authorization table (plan sections 6.0, 12 and 15 R7–R9)."""

from dataclasses import dataclass

from avk_agents.schemas.tools import Principal, Role


@dataclass(frozen=True)
class Access:
    scope: str
    role: Role | None = None

    def allows(self, principal: Principal, scopes: list[str]) -> bool:
        return self.scope in scopes and (self.role is None or principal.role == self.role)


READ = Access("avk:read")
COMPUTE = Access("avk:compute")
APPROVE = Access("avk:approve", "reviewer")

# The HTTP tools listed in docs/interfaces.md use this table, including read tools.
TOOL_ACCESS = {
    "data": dict.fromkeys(
        (
            "list_runs",
            "describe_run",
            "list_measures",
            "get_measure",
            "compare_runs",
            "get_rollforward",
            "check_identity",
            "attribute_movement",
            "list_assumption_sets",
            "diff_assumptions",
            "get_assumption_table",
            "run_analytic",
            "get_evidence",
            "query_sql",
        ),
        READ,
    ),
    "engine": {
        **dict.fromkeys(
            (
                "describe_capabilities",
                "validate_run_spec",
                "list_templates",
                "list_jobs",
                "get_cashflow_vectors",
                "estimate_cost",
                "get_job",
                "wait_job",
                "get_run",
                "get_aoc_result",
                "get_ladder_result",
                "run_sandboxed_script",
            ),
            READ,
        ),
        **dict.fromkeys(
            (
                "submit_run",
                "submit_shock_ladder",
                "submit_aoc",
                "submit_cohort_rerun",
                "cancel_job",
            ),
            COMPUTE,
        ),
        "issue_approval": APPROVE,
    },
    "docs": dict.fromkeys(
        (
            "search_methodology",
            "get_run_settings_explained",
            "get_governance_record",
            "get_section",
            "get_passage",
            "explain_formula",
            "get_output_column",
            "get_regulatory_reference",
        ),
        READ,
    ),
}
