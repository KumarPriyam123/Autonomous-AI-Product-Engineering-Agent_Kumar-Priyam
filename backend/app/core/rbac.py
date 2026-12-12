"""Role-based access control.

One table maps permissions to roles. The API checks it on every endpoint, and the
tool gateway checks it again before the agent acts on someone's behalf, so the
agent can never do more than the person whose case it is working on (plus the
agent's own service permissions defined in policy.yaml).
"""
from __future__ import annotations

from ..models import Role

R = Role

PERMISSIONS: dict[str, set[Role]] = {
    # cases
    "case.create": {R.requester, R.pm, R.engineer, R.approver, R.compliance, R.admin},
    "case.read_own": {R.requester, R.pm, R.engineer, R.approver, R.compliance, R.admin},
    "case.read_all": {R.pm, R.engineer, R.approver, R.compliance, R.admin},
    "case.message": {R.requester, R.pm, R.engineer, R.approver, R.compliance, R.admin},
    "case.validate": {R.requester, R.admin},
    "case.reopen": {R.requester, R.pm, R.engineer, R.admin},
    # decisions about the AI's work
    "classification.override": {R.pm, R.engineer, R.admin},
    "prd.edit": {R.pm, R.admin},
    "prd.approve": {R.approver, R.pm, R.admin},
    "conflict.resolve": {R.pm, R.approver, R.admin},
    "approval.decide": {R.approver, R.pm, R.engineer, R.compliance, R.admin},
    "ticket.update": {R.engineer, R.pm, R.admin},
    "fix.review": {R.engineer, R.admin},
    # knowledge + learning
    "knowledge.read": {R.requester, R.pm, R.engineer, R.approver, R.compliance, R.admin},
    "knowledge.write": {R.pm, R.engineer, R.compliance, R.admin},
    "feedback.create": {R.requester, R.pm, R.engineer, R.approver, R.compliance, R.admin},
    # platform
    "audit.read": {R.pm, R.engineer, R.compliance, R.admin},
    "metrics.read": {R.pm, R.engineer, R.admin},
    "eval.run": {R.admin, R.engineer},
    "faults.manage": {R.admin},
    "users.manage": {R.admin},
}


def has_permission(role: str | Role, permission: str) -> bool:
    try:
        r = Role(role)
    except ValueError:
        return False
    return r in PERMISSIONS.get(permission, set())


def permissions_for(role: str | Role) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if Role(role) in roles)
