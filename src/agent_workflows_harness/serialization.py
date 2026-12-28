from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

from .models import SkillPlan

if TYPE_CHECKING:  # pragma: no cover - import cycle guard for type checkers only
    from .config import ModelConfig
    from .ontology import Derivation
    from .ontology_packs import OntologyComposition


def plan_to_dict(
    plan: SkillPlan,
    derivations: "Sequence[Derivation]" = (),
    composition: "OntologyComposition | None" = None,
    model_config: "ModelConfig | None" = None,
) -> dict:
    """Convert a skill plan into stable JSON-compatible data.

    ``derivations`` records how ontology-backed facts were inferred. The key is
    omitted when empty so keyword-classified output stays byte-identical.
    """

    data = {
        "request": {
            "request_id": plan.request.request_id,
            "request_type": plan.request.request_type,
            "properties": sorted(plan.request.properties),
        },
        "selected": [
            {
                "order": skill.order,
                "skill_id": skill.skill_id,
                "reason": skill.reason,
            }
            for skill in plan.selected
        ],
        "blocked": [
            {
                "skill_id": skill.skill_id,
                "reason": skill.reason,
            }
            for skill in plan.blocked
        ],
    }
    if derivations:
        data["derived"] = [item.to_dict() for item in derivations]
    if composition is not None and composition.packs:
        data["ontology_composition"] = composition.to_dict()
    if model_config is not None and not model_config.is_empty:
        data["models"] = model_config.to_dict()
    return data
