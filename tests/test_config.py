from __future__ import annotations

import json
import pytest

from agent_workflows_harness import (
    DEFAULT_CONFIG_FILENAME,
    INHERIT_MODEL,
    ModelConfig,
    RequestFacts,
    cli,
    discover_config_path,
    load_model_config,
    resolve_model_config,
    select_plan,
)
from agent_workflows_harness.serialization import plan_to_dict


def test_model_config_precedence_and_inherit():
    cfg = ModelConfig.from_dict(
        {
            "models": {
                "coordinator": "claude-sonnet-4",
                "subagent": "gpt-5.4-mini",
                "roles": {
                    "architect": "gpt-5.4",
                    "critic": "INHERIT",
                },
            }
        },
        source=".agent-workflows.json",
    )

    assert cfg.coordinator == "claude-sonnet-4"
    assert cfg.subagent == "gpt-5.4-mini"
    assert cfg.model_for_role("architect") == "gpt-5.4"
    assert cfg.model_for_role("critic") is None
    assert cfg.model_for_role("reviewer") == "gpt-5.4-mini"
    assert cfg.model_for_role("implementer") == "gpt-5.4-mini"
    assert dict(cfg.roles)["critic"] == INHERIT_MODEL

    with pytest.raises(ValueError, match="unsupported model role"):
        cfg.model_for_role("planner")


@pytest.mark.parametrize(
    "payload,match",
    [
        (["not", "a", "dict"], "configuration root"),
        ({"unknown": {}}, "unsupported configuration keys"),
        ({"models": "bad"}, "models must be a JSON object"),
        ({"models": {"extra": "x"}}, "unsupported models keys"),
        ({"models": {"coordinator": "   "}}, "must not be empty"),
        ({"models": {"subagent": 123}}, "must be a string or null"),
        ({"models": {"roles": []}}, "models.roles must be a JSON object"),
        ({"models": {"roles": {"unknown": "x"}}}, "unsupported model role"),
        ({"models": {"roles": {"architect": ""}}}, "must not be empty"),
    ],
)
def test_model_config_validation_rejects_invalid_inputs(payload, match):
    with pytest.raises(ValueError, match=match):
        ModelConfig.from_dict(payload)


def test_discover_config_path_respects_git_boundary(tmp_path):
    outer_config = tmp_path / DEFAULT_CONFIG_FILENAME
    outer_config.write_text(json.dumps({"models": {"subagent": "outer"}}), encoding="utf-8")

    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    nested = repo / "a" / "b"
    nested.mkdir(parents=True)

    assert discover_config_path(nested) is None

    repo_config = repo / DEFAULT_CONFIG_FILENAME
    repo_config.write_text(json.dumps({"models": {"subagent": "inner"}}), encoding="utf-8")
    assert discover_config_path(nested) == repo_config


def test_plan_to_dict_omits_models_when_empty():
    plan = select_plan(RequestFacts.from_properties({"trivial"}))
    without_models = plan_to_dict(plan)
    with_empty = plan_to_dict(plan, model_config=ModelConfig())

    assert "models" not in without_models
    assert without_models == with_empty


def test_cli_auto_discovers_config_and_applies_overrides(tmp_path, monkeypatch, capsys):
    config_file = tmp_path / DEFAULT_CONFIG_FILENAME
    config_file.write_text(
        json.dumps(
            {
                "models": {
                    "coordinator": "claude-sonnet-4",
                    "subagent": "gpt-5.4-mini",
                    "roles": {"architect": "gpt-5.4"},
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)

    log_path = tmp_path / "decisions.jsonl"
    rc = cli.main(
        [
            "--property",
            "trivial",
            "--role-model",
            "critic=inherit",
            "--decision-log",
            str(log_path),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["models"] == {
        "coordinator": "claude-sonnet-4",
        "subagent": "gpt-5.4-mini",
        "roles": {"architect": "gpt-5.4", "critic": "inherit"},
        "source": f"{config_file} + cli",
    }

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["plan"]["models"] == out["models"]


def test_cli_no_config_and_text_output(tmp_path, monkeypatch, capsys):
    config_file = tmp_path / DEFAULT_CONFIG_FILENAME
    config_file.write_text(json.dumps({"models": {"subagent": "gpt-5.4-mini"}}), encoding="utf-8")
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)

    assert cli.main(["--no-config", "--property", "trivial"]) == 0
    plain = json.loads(capsys.readouterr().out)
    assert "models" not in plain

    assert (
        cli.main(
            [
                "--no-config",
                "--coordinator-model",
                "claude-sonnet-4",
                "--property",
                "trivial",
                "--text",
            ]
        )
        == 0
    )
    text_out = capsys.readouterr().out
    assert 'models: {"coordinator": "claude-sonnet-4", "roles": {}, "source": "cli", "subagent": null}' in text_out


def test_cli_explicit_config_and_invalid_args_exit_2(tmp_path, capsys):
    explicit = tmp_path / "custom.json"
    explicit.write_text(json.dumps({"models": {"coordinator": "gpt-5.4"}}), encoding="utf-8")

    assert cli.main(["--config", str(explicit), "--property", "trivial"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["models"]["coordinator"] == "gpt-5.4"
    assert out["models"]["source"] == str(explicit)

    with pytest.raises(SystemExit) as exc:
        cli.main(["--config", str(explicit), "--no-config", "--property", "trivial"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--config", str(tmp_path / "missing.json"), "--property", "trivial"])
    assert exc.value.code == 2

    with pytest.raises(SystemExit) as exc:
        cli.main(["--no-config", "--role-model", "architect", "--property", "trivial"])
    assert exc.value.code == 2

    loaded = load_model_config(explicit)
    assert loaded.coordinator == "gpt-5.4"
    assert resolve_model_config(config_path=str(explicit), coordinator="inherit").is_empty
