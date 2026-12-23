"""The one table of OAuth scopes for the HTTP tool servers (plan sections 6.0, 12 and 15 R8).

Every tool of the three servers has one `Access` entry. The table is read by:

- the resource servers (`mcp_servers/http.py`), which refuse a `tools/call` with 403
  `insufficient_scope` unless one of the tool's grants holds, and advertise the scopes in their
  protected-resource metadata;
- the development issuer and the agent's client-credentials requests (`granted_scopes`), which
  ask for exactly the scopes a role may hold;
- `docs/interfaces.md` section 4.4, which prints `access_table()`; a test keeps the copy in step.

A grant needs both its scope in the token and the caller's role in the grant. Approving is a
reviewer's capability (`avk:approve`). A requester may still confirm their *own* request when it
needs only requester approval (plan 5.2 and R8: reviewer approval is for heavy jobs); that
confirmation is part of their compute right, so it rides on `avk:compute`. The engine then
applies the rules of interfaces 5.2 itself: a requester approves only their own requests, and a
request that needs a reviewer needs a reviewer's (or admin's) approval.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import get_args

from avk_agents.schemas.tools import Principal, Role

READ_SCOPE = "avk:read"
COMPUTE_SCOPE = "avk:compute"
APPROVE_SCOPE = "avk:approve"
ROLES: tuple[Role, ...] = get_args(Role)


@dataclass(frozen=True)
class Grant:
    """One way to be allowed a tool: a scope in the token and a role in `roles`."""

    scope: str
    roles: frozenset[Role]
    note: str = ""

    def allows(self, principal: Principal, scopes: Collection[str]) -> bool:
        return self.scope in scopes and principal.role in self.roles


@dataclass(frozen=True)
class Access:
    """A tool's grants; any one of them suffices. A refusal names the first grant's scope."""

    grants: tuple[Grant, ...]

    @property
    def scope(self) -> str:
        return self.grants[0].scope

    def allows(self, principal: Principal, scopes: Collection[str]) -> bool:
        return any(grant.allows(principal, scopes) for grant in self.grants)


_ANYONE = frozenset(ROLES)
_COMPUTERS = frozenset[Role]({"requester", "reviewer", "admin"})
_APPROVERS = frozenset[Role]({"reviewer", "admin"})

READ = Access((Grant(READ_SCOPE, _ANYONE),))
COMPUTE = Access((Grant(COMPUTE_SCOPE, _COMPUTERS),))
APPROVE = Access(
    (
        Grant(APPROVE_SCOPE, _APPROVERS),
        Grant(
            COMPUTE_SCOPE,
            frozenset[Role]({"requester"}),
            note="own requests that need only requester approval",
        ),
    )
)

TOOL_ACCESS: dict[str, dict[str, Access]] = {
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
                "get_decision",
                "get_run_standing",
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
        "revoke_decision": Access((Grant(APPROVE_SCOPE, _APPROVERS),)),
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


def server_scopes(server: str) -> list[str]:
    """Every scope a tool of `server` can need, for its protected-resource metadata."""
    access = TOOL_ACCESS[server].values()
    return sorted({grant.scope for rule in access for grant in rule.grants})


def granted_scopes(role: Role, server: str) -> list[str]:
    """The scopes a token for `role` on `server` carries: every scope of a grant to the role."""
    access = TOOL_ACCESS[server].values()
    return sorted({grant.scope for rule in access for grant in rule.grants if role in grant.roles})


def access_table() -> str:
    """The table as Markdown, as `docs/interfaces.md` section 4.4 prints it."""

    def roles(grant: Grant) -> str:
        names = (
            "any role"
            if grant.roles == _ANYONE
            else ", ".join(r for r in ROLES if r in grant.roles)
        )
        return f"`{grant.scope}` with {names}" + (f" ({grant.note})" if grant.note else "")

    lines = ["| Server | Tools | Needs |", "|---|---|---|"]
    for server, tools in TOOL_ACCESS.items():
        groups: dict[Access, list[str]] = {}
        for tool, rule in tools.items():
            groups.setdefault(rule, []).append(tool)
        for rule, names in groups.items():
            needs = "; or ".join(roles(grant) for grant in rule.grants)
            lines.append(f"| {server} | {', '.join(f'`{n}`' for n in names)} | {needs} |")
    return "\n".join(lines)
