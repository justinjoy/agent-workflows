"""Wirelog-based harness for selecting atomic skills through PyreWire."""

from .config import (
    DEFAULT_CONFIG_FILENAME,
    INHERIT_MODEL,
    SUPPORTED_MODEL_ROLES,
    ModelConfig,
    discover_config_path,
    load_model_config,
    resolve_model_config,
)
from .models import BlockedSkill, RequestFacts, SelectedSkill, SkillDefinition, SkillPlan
from .ontology import (
    DEFAULT_ONTOLOGY,
    Derivation,
    Ontology,
    derive,
    derived_properties,
    load_ontology,
)
from .ontology_packs import (
    OntologyPack,
    OntologyComposition,
    compose_ontology,
    load_pack,
    list_builtin_packs,
)
from .selector import (
    HarnessError,
    SelectorRuleConflictError,
    select_plan,
    select_skills,
)

__all__ = [
    "BlockedSkill",
    "DEFAULT_CONFIG_FILENAME",
    "DEFAULT_ONTOLOGY",
    "Derivation",
    "HarnessError",
    "INHERIT_MODEL",
    "ModelConfig",
    "Ontology",
    "OntologyPack",
    "OntologyComposition",
    "SUPPORTED_MODEL_ROLES",
    "compose_ontology",
    "discover_config_path",
    "load_model_config",
    "load_pack",
    "list_builtin_packs",
    "RequestFacts",
    "resolve_model_config",
    "SelectedSkill",
    "SelectorRuleConflictError",
    "SkillDefinition",
    "SkillPlan",
    "derive",
    "derived_properties",
    "load_ontology",
    "select_plan",
    "select_skills",
]
