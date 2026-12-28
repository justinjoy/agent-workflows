from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from .models import SkillPlan
from .serialization import plan_to_dict

if TYPE_CHECKING:  # pragma: no cover - import cycle guard for type checkers only
    from .config import ModelConfig
    from .ontology import Derivation
    from .ontology_packs import OntologyComposition


def append_decision_record(
    path: str | Path,
    plan: SkillPlan,
    derivations: "Sequence[Derivation]" = (),
    composition: "OntologyComposition | None" = None,
    model_config: "ModelConfig | None" = None,
) -> None:
    """Append one durable harness decision record as JSON Lines."""

    record = {
        "event_type": "agent_workflow.skill_plan_selected",
        "recorded_at": datetime.now(UTC).isoformat(),
        "plan": plan_to_dict(plan, derivations, composition, model_config),
    }
    _append(path, record)


def append_failure_record(path: str | Path, kind: str, cause: str) -> None:
    """Append one durable record for a run that produced no plan.

    Without this, a harness that cannot select a plan leaves no trace at all,
    which is indistinguishable from a run that was never started.
    """

    _append(
        path,
        {
            "event_type": "agent_workflow.skill_plan_failed",
            "recorded_at": datetime.now(UTC).isoformat(),
            "error": {"kind": kind, "cause": cause},
        },
    )


def _append(path: str | Path, record: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True))
        fh.write("\n")
