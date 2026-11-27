"""续约调度忽略优先级读轨审计。"""
from __future__ import annotations

from app.services import hbprio as core
from app.services import hbprio_cutover as cutover
from app.services import hbprio_dualwrite as dual


def audit_summary() -> dict:
    return {
        "title": "续约调度忽略优先级审计",
        "core": core.dashboard(),
        "cutover": cutover.board(),
        "dualwrite": dual.dual_board(),
        "half": core.half_fix_display(),
    }
