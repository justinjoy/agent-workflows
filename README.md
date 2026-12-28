# Agent Workflows

English | [한국어](README.ko.md)

Shared agent skills for Codex, Claude Code, Antigravity, GitHub Copilot CLI,
and Cursor.

`implementation-skill` is now a Wirelog-based harness evaluated through
PyreWire. It keeps the stable host entrypoint, but splits implementation work
into smaller atomic skills and uses explicit rules to select the skill plan for
each request.

Every change, including documentation, is validated, independently reviewed,
approved by Architect and Critic, and committed as an atomic unit. Every run
reports its result, including a run a gate rejects before any commit.

Optional ontology packs add security, data-change and deployment validation.
Each selected domain check runs before review and commit, and reports evidence
for the exact candidate. Missing required validation blocks commit.

## Included Skills

- `implementation-skill`: Wirelog-based harness entrypoint that selects atomic implementation skills through PyreWire.
- `close-open-issues-goal`: persistent workflow for reducing open repository issues to zero.

## Ontology Packs

```bash
agent-workflows-harness --list-ontology-packs
agent-workflows-harness --ontology-pack security --touches secret_handling --scope one_line
agent-workflows-harness --ontology-pack data-change --ontology-pack deployment --touches schema_migration --touches deployment_manifest
```

Use repeated `--ontology-pack` arguments for built-in IDs or local JSON files.
Packs extend the default core, or the replacement base supplied by `--ontology`.
Dependencies must be supplied explicitly. The merged vocabulary is available
with `--print-ontology`; plans include relation-level provenance in
`ontology_composition` and `derived`.
See [pack composition and repository extensions](docs/how-it-works.md#ontology-packs).

## Harness CLI

Install the Python package when you want to run the selector locally. The
package requires PyreWire 1.2.0 or newer within the stable 1.x API line:

```bash
python3 -m pip install -e ".[dev]"
```

Then select a skill plan:

```bash
agent-workflows-harness "refactor auth workflow and add tests"
```

The command emits JSON with request facts, selected skills, blocked skills, and
rule reasons. Add `--decision-log path/to/decisions.jsonl` to append a durable
selection record for the run.

To configure coordinator, default subagent, or per-role (`architect`, `critic`,
`implementer`, `reviewer`) models, place `.agent-workflows.json` in your
repository or pass `--config path/to/config.json` (`--no-config` ignores
auto-discovery), and override per run with `--coordinator-model`,
`--subagent-model`, or `--role-model ROLE=MODEL`:

```bash
agent-workflows-harness --coordinator-model gpt-5.4 --subagent-model gpt-5.4-mini --role-model critic=inherit "refactor auth workflow"
```

Requests can also be stated as ontology triples instead of prose. The harness
infers request properties from a declared class hierarchy, so a surface is
recognized by what it *is* rather than by the words used to describe it:

```bash
agent-workflows-harness --touches session_module --scope one_line
```

`session_module` contains none of the keywords the text classifier knows, yet
`AuthSurface ⊑ SharedBehavior` still selects planning, critique, and broad
tests. Each inferred property is reported with the subsumption path that
produced it. `--print-ontology` prints the vocabulary a request may draw on, so
a name for `--touches` or `--scope` is read rather than guessed. Use
`--ontology path/to/tbox.json` to supply your own TBox; adding vocabulary is a
data change rather than a code change, and the same flag shows what a supplied
file loaded as. See
[How it works](docs/how-it-works.md#ontology-fact-source).

`--graph DIR` writes the run itself out as a Graphviz DOT file named
`agent-workflows-<UTC timestamp>.dot` -- the active TBox plus the properties
this request derived and the skills it selected or blocked. The directory is
used as given and only the filename varies; omit the value to write into the
system temporary directory:

```bash
agent-workflows-harness --touches session_module --scope one_line --graph
# graph written: /tmp/agent-workflows-20260818T111907250000Z.dot
dot -Tsvg /tmp/agent-workflows-20260818T111907250000Z.dot -o run.svg
```

The path is reported on stderr, so stdout stays the JSON document a caller
parses. See [How it works](docs/how-it-works.md#run-graph).

Plugin hosts resolve the harness from `PATH`, the current workspace's `.venv`,
or an importable active Python environment, in that order. They try every
available form before treating the runtime as unavailable and do not install
dependencies or rewrite the host environment automatically. See
[Installation](docs/installation.md#harness-command-resolution) for the exact
commands.

GitHub Copilot CLI can install the plugin directly from this repository:

```bash
copilot plugin install justinjoy/agent-workflows:plugins/dev-workflows
```

Then use `/implementation-skill`, or ask Copilot to use the
`implementation-skill` skill. The plugin's `bin/` launcher makes the harness
available to Copilot without requiring the repository's `.venv` to be on
`PATH`.

Cursor imports the plugin from this repository's `.cursor-plugin/marketplace.json`
(Customize, then From GitHub Repository). Then use `/implementation-skill`. See
[Installation](docs/installation.md#cursor).

Supported PyreWire wheels include the Wirelog runtime. `WIRELOG_LIB` is only
needed to override the bundled library or when using a custom/source-built
PyreWire installation.

## Docs

- [How it works](docs/how-it-works.md)
- [Installation](docs/installation.md)
- [Maintenance](docs/maintenance.md)

## License

APACHE-2.0
