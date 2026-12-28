"""Configuration loading and resolution for coordinator and subagent models."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


DEFAULT_CONFIG_FILENAME = ".agent-workflows.json"
INHERIT_MODEL = "inherit"
SUPPORTED_MODEL_ROLES = frozenset({"architect", "critic", "implementer", "reviewer"})
_ALLOWED_TOP_LEVEL_KEYS = frozenset({"models"})
_ALLOWED_MODELS_KEYS = frozenset({"coordinator", "subagent", "roles"})


def _normalize_model_value(value: object, *, field_name: str, preserve_inherit: bool) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string or null")
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_name} must not be empty")
    if stripped.lower() == INHERIT_MODEL:
        return INHERIT_MODEL if preserve_inherit else None
    return stripped


def _validate_role(role: object) -> str:
    if not isinstance(role, str) or role not in SUPPORTED_MODEL_ROLES:
        supported = ", ".join(sorted(SUPPORTED_MODEL_ROLES))
        raise ValueError(f"unsupported model role {role!r}; expected one of: {supported}")
    return role


@dataclass(frozen=True)
class ModelConfig:
    """Resolved model configuration for the coordinator and dispatched roles."""

    coordinator: str | None = None
    subagent: str | None = None
    roles: tuple[tuple[str, str], ...] = ()
    source: str | None = None

    def __post_init__(self) -> None:
        coordinator = _normalize_model_value(
            self.coordinator,
            field_name="models.coordinator",
            preserve_inherit=False,
        )
        subagent = _normalize_model_value(
            self.subagent,
            field_name="models.subagent",
            preserve_inherit=False,
        )

        normalized_roles: dict[str, str] = {}
        for item in self.roles:
            if not isinstance(item, tuple) or len(item) != 2:
                raise ValueError("models.roles entries must be (role, model) pairs")
            raw_role, raw_model = item
            role = _validate_role(raw_role)
            if role in normalized_roles:
                raise ValueError(f"duplicate model role {role!r}")
            model = _normalize_model_value(
                raw_model,
                field_name=f"models.roles.{role}",
                preserve_inherit=True,
            )
            if model is None:
                raise ValueError(f"models.roles.{role} must not be null")
            normalized_roles[role] = model

        if self.source is not None and not isinstance(self.source, str):
            raise ValueError("source must be a string or null")

        object.__setattr__(self, "coordinator", coordinator)
        object.__setattr__(self, "subagent", subagent)
        object.__setattr__(self, "roles", tuple(sorted(normalized_roles.items())))

    @property
    def is_empty(self) -> bool:
        """Return True when no coordinator, subagent, or role models are set."""

        return self.coordinator is None and self.subagent is None and not self.roles

    def model_for_role(self, role: str) -> str | None:
        """Return the effective model for ``role``, or None to inherit session model."""

        validated = _validate_role(role)
        role_map = dict(self.roles)
        if validated in role_map:
            value = role_map[validated]
            return None if value == INHERIT_MODEL else value
        return self.subagent

    def to_dict(self) -> dict:
        """Serialize to stable JSON-compatible data."""

        data: dict[str, object] = {
            "coordinator": self.coordinator,
            "subagent": self.subagent,
            "roles": dict(self.roles),
        }
        if self.source:
            data["source"] = self.source
        return data

    @classmethod
    def from_dict(cls, data: dict, *, source: str | None = None) -> "ModelConfig":
        """Parse and validate a configuration document."""

        if not isinstance(data, dict):
            raise ValueError("configuration root must be a JSON object")
        unknown_top = set(data) - _ALLOWED_TOP_LEVEL_KEYS
        if unknown_top:
            keys = ", ".join(sorted(repr(key) for key in unknown_top))
            raise ValueError(f"unsupported configuration keys: {keys}")

        raw_models = data.get("models")
        if raw_models is None:
            return cls(source=source)
        if not isinstance(raw_models, dict):
            raise ValueError("models must be a JSON object")

        unknown_models = set(raw_models) - _ALLOWED_MODELS_KEYS
        if unknown_models:
            keys = ", ".join(sorted(repr(key) for key in unknown_models))
            raise ValueError(f"unsupported models keys: {keys}")

        coordinator = _normalize_model_value(
            raw_models.get("coordinator"),
            field_name="models.coordinator",
            preserve_inherit=False,
        )
        subagent = _normalize_model_value(
            raw_models.get("subagent"),
            field_name="models.subagent",
            preserve_inherit=False,
        )

        raw_roles = raw_models.get("roles")
        roles: list[tuple[str, str]] = []
        if raw_roles is not None:
            if not isinstance(raw_roles, dict):
                raise ValueError("models.roles must be a JSON object")
            for raw_role, raw_model in raw_roles.items():
                role = _validate_role(raw_role)
                model = _normalize_model_value(
                    raw_model,
                    field_name=f"models.roles.{role}",
                    preserve_inherit=True,
                )
                if model is not None:
                    roles.append((role, model))

        return cls(
            coordinator=coordinator,
            subagent=subagent,
            roles=tuple(roles),
            source=source,
        )

    def with_overrides(
        self,
        *,
        coordinator: str | None = None,
        subagent: str | None = None,
        role_overrides: Sequence[tuple[str, str]] = (),
        source_suffix: str = "cli",
    ) -> "ModelConfig":
        """Return a new ModelConfig with CLI or caller overrides applied."""

        next_coordinator = self.coordinator
        next_subagent = self.subagent
        next_roles = dict(self.roles)
        changed = False

        if coordinator is not None:
            next_coordinator = _normalize_model_value(
                coordinator,
                field_name="--coordinator-model",
                preserve_inherit=False,
            )
            changed = True

        if subagent is not None:
            next_subagent = _normalize_model_value(
                subagent,
                field_name="--subagent-model",
                preserve_inherit=False,
            )
            changed = True

        for raw_role, raw_model in role_overrides:
            role = _validate_role(raw_role)
            model = _normalize_model_value(
                raw_model,
                field_name=f"--role-model ({role})",
                preserve_inherit=True,
            )
            if model is None:
                raise ValueError(f"--role-model ({role}) must not be null")
            next_roles[role] = model
            changed = True

        next_source = self.source
        if changed:
            next_source = f"{self.source} + {source_suffix}" if self.source else source_suffix

        return ModelConfig(
            coordinator=next_coordinator,
            subagent=next_subagent,
            roles=tuple(next_roles.items()),
            source=next_source,
        )


def parse_role_model_override(raw: str) -> tuple[str, str]:
    """Parse a ``ROLE=MODEL`` CLI override string."""

    if "=" not in raw:
        raise ValueError(f"invalid --role-model {raw!r}; expected ROLE=MODEL")
    raw_role, raw_model = raw.split("=", 1)
    role = _validate_role(raw_role.strip())
    model = _normalize_model_value(
        raw_model,
        field_name=f"--role-model ({role})",
        preserve_inherit=True,
    )
    assert model is not None
    return role, model


def discover_config_path(start_dir: Path | None = None) -> Path | None:
    """Walk upward from ``start_dir`` to find ``.agent-workflows.json``."""

    current = (start_dir or Path.cwd()).resolve()
    while True:
        candidate = current / DEFAULT_CONFIG_FILENAME
        if candidate.is_file():
            return candidate
        if (current / ".git").exists():
            return None
        if current.parent == current:
            return None
        current = current.parent


def load_model_config(path: str | Path) -> ModelConfig:
    """Load and validate a JSON model configuration file."""

    target = Path(path)
    try:
        raw_text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read config {str(path)!r}: {exc}") from exc
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in config {str(path)!r}: {exc}") from exc
    return ModelConfig.from_dict(data, source=str(path))


def resolve_model_config(
    *,
    config_path: str | None = None,
    no_config: bool = False,
    coordinator: str | None = None,
    subagent: str | None = None,
    role_models: Sequence[str] = (),
    start_dir: Path | None = None,
) -> ModelConfig:
    """Resolve model configuration from file discovery and CLI overrides."""

    if config_path is not None and no_config:
        raise ValueError("--config cannot combine with --no-config")

    if config_path is not None:
        base = load_model_config(config_path)
    elif not no_config:
        discovered = discover_config_path(start_dir)
        base = load_model_config(discovered) if discovered is not None else ModelConfig()
    else:
        base = ModelConfig()

    parsed_roles = [parse_role_model_override(item) for item in role_models]
    return base.with_overrides(
        coordinator=coordinator,
        subagent=subagent,
        role_overrides=parsed_roles,
    )
