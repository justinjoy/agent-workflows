from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from .config import resolve_model_config
from .facts import classify_request
from .models import RequestFacts
from .decision_log import append_decision_record, append_failure_record
from .dotgraph import BUNDLED_SOURCE, write_graph
from .ontology import DEFAULT_ONTOLOGY, derive, load_ontology
from .ontology_packs import compose_ontology, load_pack, list_builtin_packs
from .serialization import plan_to_dict
from .selector import HarnessError, SelectorRuleConflictError, select_plan


# Distinct from argparse's usage-error 2, so a caller can tell a dead runtime
# from bad input, and a rule defect from either.
EXIT_SELECTOR_UNAVAILABLE = 3
EXIT_RULE_CONFLICT = 4
EXIT_HARNESS_ERROR = 5
RUNTIME_MESSAGE = (
    "PyreWire/Wirelog runtime unavailable. Ensure pyrewire is installed and "
    "WIRELOG_LIB points to libwirelog."
)
CONFLICT_MESSAGE = (
    "Wirelog rules disagree about the same skill. The plan is not a "
    "deterministic function of the request facts; fix the rules."
)
HARNESS_MESSAGE = (
    "The harness failed before producing a plan. This is a defect in the "
    "harness itself, not in the request or the environment."
)
# One table so a kind and its exit code cannot drift apart.
EXIT_BY_KIND = {
    "selector_unavailable": EXIT_SELECTOR_UNAVAILABLE,
    "rule_conflict": EXIT_RULE_CONFLICT,
    "harness_error": EXIT_HARNESS_ERROR,
}
MESSAGE_BY_KIND = {
    "selector_unavailable": RUNTIME_MESSAGE,
    "rule_conflict": CONFLICT_MESSAGE,
    "harness_error": HARNESS_MESSAGE,
}
# Which kind each harness failure reaches the caller as. The kind tables above
# cannot enforce this on their own: they are keyed by kind, so a new
# HarnessError subclass added without an entry here trips none of them and
# arrives as `selector_unavailable`, sending an operator to check WIRELOG_LIB
# for a defect in the harness.
KIND_BY_EXCEPTION = {
    SelectorRuleConflictError: "rule_conflict",
}


# The invariant halves of the vocabulary hint, named so the sentence has one
# home. Tests must keep spelling them out literally rather than importing these:
# the guard that the hint still starts and ends this way exists because
# removeprefix/removesuffix are no-ops on a mismatch, and it becomes
# unfalsifiable the moment both sides read the same constant.
HINT_PREFIX = "run "
HINT_SUFFIX = " to list the declared vocabulary"
# Characters a path can carry unquoted in every shell a caller might paste
# into. A backslash is deliberately absent: bare, POSIX shells consume it, so
# a Windows path is always quoted even when it looks harmless.
_BARE_PATH = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@+=:,./-_"
)


def _quote_path(path: str) -> str:
    """Quote a path so the emitted hint runs in sh, PowerShell, and cmd alike.

    Double quotes rather than the POSIX single-quote form: measured against all
    three, single quotes are literal text in cmd and mis-escape an apostrophe in
    PowerShell, which doubles an embedded quote instead. Double quotes are
    honoured by all three and leave backslashes literal in each.

    The residual cost is variable expansion inside double quotes, and it is not
    POSIX-only: sh and PowerShell both expand `$`, and cmd expands `%VAR%`. A
    path like `C:\\$Recycle.Bin` exists on every Windows machine. Double quotes
    still dominate, because the alternative is broken for ordinary paths rather
    than exotic ones.
    """

    if path and all(character in _BARE_PATH for character in path):
        return path
    return '"' + path.replace('"', '\\"') + '"'


def _fail(args: argparse.Namespace, kind: str, cause: str) -> int:
    """Report a run that produced no plan and return its exit code."""

    _emit_error(args, kind, MESSAGE_BY_KIND[kind], cause)
    return EXIT_BY_KIND[kind]


def _emit_error(args: argparse.Namespace, kind: str, message: str, cause: str) -> None:
    """Report a run that produced no plan on stdout, stderr, and the log.

    A caller that captures only stdout used to see an empty string here and
    could read it as "no plan" instead of "no answer". The document carries no
    `selected` key so that misreading fails loudly.

    `cause` is the raw exception text and may name absolute paths or the
    `WIRELOG_LIB` value. That is deliberate: this is a local developer CLI and
    the path is the actionable part of the diagnostic.
    """

    cause = " ".join(str(cause).split())
    print(f"{kind}: {message} Cause: {cause}", file=sys.stderr)
    if args.text:
        print(f"error: {kind} # {cause}")
    else:
        print(
            json.dumps(
                {"error": {"kind": kind, "message": message, "cause": cause}},
                indent=2,
                sort_keys=True,
            )
        )
    if args.graph is not None:
        print(f"graph not written: {kind} produced no plan to graph", file=sys.stderr)
    _record(args.decision_log, append_failure_record, kind, cause)


def _graph(args: argparse.Namespace, ontology, plan, derivations) -> None:
    """Write this run's graph without letting the write break the run.

    The same contract as _record: an unwritable target must not change the
    exit code or suppress output already produced. It reports success too,
    which _record does not need to: a --decision-log path was always supplied
    by the caller, while a --graph path may have defaulted to the system temp
    directory, and silence would leave that caller with no way to find it.
    """

    if args.graph is None:
        return
    try:
        target = write_graph(
            args.graph,
            ontology,
            plan,
            derivations,
            source=args.ontology_source,
        )
    except (OSError, ValueError) as exc:
        print(f"graph not written: {args.graph!r}: {exc}", file=sys.stderr)
        return
    print(f"graph written: {target}", file=sys.stderr)


def _record(path: str | None, append, *record_args) -> None:
    """Append a durable record without letting the log break the run.

    An unwritable log path must not change the exit code or suppress output
    that was already produced. It is a trace, not the answer.
    """

    # Only an absent flag skips the record. An empty --decision-log value is a
    # caller mistake and must warn rather than drop the trace in silence.
    if path is None:
        return
    try:
        append(path, *record_args)
    except (OSError, ValueError) as exc:
        print(f"decision log unavailable: {path!r}: {exc}", file=sys.stderr)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Select agent workflow skills with PyreWire.")
    parser.add_argument("request", nargs="*", help="Natural language request to classify.")
    parser.add_argument(
        "--property",
        action="append",
        default=[],
        help="Explicit request fact property. Can be supplied multiple times.",
    )
    parser.add_argument(
        "--touches",
        action="append",
        default=[],
        metavar="SURFACE",
        help=(
            "ABox triple: a declared ontology surface this request touches. "
            "Request properties are inferred from the surface class hierarchy. "
            "Can be supplied multiple times."
        ),
    )
    parser.add_argument(
        "--scope",
        action="append",
        default=[],
        metavar="SCOPE",
        help="ABox triple: a declared ontology scope for this request.",
    )
    parser.add_argument(
        "--ontology",
        metavar="PATH",
        help="JSON TBox document replacing the bundled default ontology.",
    )
    parser.add_argument(
        "--ontology-pack", action="append", default=[], metavar="NAME_OR_PATH",
        help="Compose an explicit built-in or local JSON pack over the base. Repeatable; dependencies must also be supplied.",
    )
    parser.add_argument(
        "--list-ontology-packs", action="store_true",
        help="List built-in pack IDs, versions, dependencies and surfaces without selecting a plan. Cannot combine with --print-ontology.",
    )
    parser.add_argument(
        "--print-ontology",
        action="store_true",
        help=(
            "Print the active TBox and exit without evaluating any facts. "
            "Honours --ontology and --text, and composes --ontology-pack; "
            "cannot combine with --list-ontology-packs; a supplied --decision-log warns "
            "and writes nothing; a supplied --graph warns and writes nothing "
            "too, because there is no selection to graph; the request text, "
            "--property, --touches, --scope, --config, --no-config, "
            "--coordinator-model, --subagent-model, and --role-model are ignored."
        ),
    )
    parser.add_argument(
        "--graph",
        nargs="?",
        # Evaluated per _parser() call, which main() makes per run. Note for
        # anyone testing this: gettempdir() memoizes into tempfile.tempdir on
        # its first call anywhere in the process, so setting TMPDIR afterwards
        # does nothing -- a test steers it by setting that module global, or
        # by running a subprocess.
        const=tempfile.gettempdir(),
        default=None,
        metavar="DIR",
        help=(
            "Write a Graphviz DOT graph of this run -- the active TBox plus "
            "the selection it produced -- into DIR, named "
            "agent-workflows-<UTC timestamp>.dot. With no value, DIR is the "
            "system temporary directory. DIR must already exist. The path is "
            "reported on stderr; stdout is unchanged. A run that selects "
            "nothing writes no graph and says so."
        ),
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help=(
            "JSON configuration file for coordinator and subagent models. "
            "Defaults to auto-discovered .agent-workflows.json in the current repository."
        ),
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="Ignore any auto-discovered .agent-workflows.json; cannot combine with --config.",
    )
    parser.add_argument(
        "--coordinator-model",
        metavar="MODEL",
        help="Override the configured coordinator model (use 'inherit' to clear).",
    )
    parser.add_argument(
        "--subagent-model",
        metavar="MODEL",
        help="Override the default model for dispatched subagents (use 'inherit' to clear).",
    )
    parser.add_argument(
        "--role-model",
        action="append",
        default=[],
        metavar="ROLE=MODEL",
        help=(
            "Override the model for a specific role (architect, critic, "
            "implementer, or reviewer; use ROLE=inherit to inherit the session model). "
            "Can be supplied multiple times."
        ),
    )
    parser.add_argument(
        "--text",
        action="store_true",
        help="Print a compact text plan instead of JSON.",
    )
    parser.add_argument(
        "--decision-log",
        help="Append the selected/blocked decision record to a JSON Lines file.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    request_text = " ".join(args.request)
    if args.list_ontology_packs and args.print_ontology:
        parser.error("--list-ontology-packs cannot combine with --print-ontology")
    if args.graph is not None and not (args.graph and Path(args.graph).is_dir()):
        # `nargs="?"` cannot tell a directory from request text, and
        # `--graph "refactor auth"` binds the text to the flag: the request
        # goes empty, RequestFacts fails closed to non_trivial, and the run
        # prints a plausible full plan for a request nobody made. Diagnosing
        # that at write time would leave the wrong answer on stdout, so it
        # exits 2 here like a bad --ontology path does.
        #
        # The empty value shares this check rather than getting its own:
        # Path("") is ".", an existing directory only by accident, and writing
        # there drops the file in the caller's working directory.
        parser.error(
            f"--graph: {args.graph!r} is not an existing directory; if that was "
            "the request text, write --graph=DIR or put the request before --graph"
        )
    try:
        model_config = resolve_model_config(
            config_path=args.config,
            no_config=args.no_config,
            coordinator=args.coordinator_model,
            subagent=args.subagent_model,
            role_models=args.role_model,
        )
        ontology = load_ontology(args.ontology) if args.ontology else None
        composition = compose_ontology(
            [load_pack(name) for name in args.ontology_pack],
            ontology or DEFAULT_ONTOLOGY,
            base_source=args.ontology or BUNDLED_SOURCE,
        )
        ontology = composition.ontology
        args.ontology_source = args.ontology or BUNDLED_SOURCE
        if composition.packs:
            args.ontology_source += " + " + ", ".join(
                f"{p['provider']} (schema {p['schema_version']}; {', '.join(p['sources'])})"
                for p in composition.to_dict()["packs"]
            )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if args.print_ontology or args.list_ontology_packs:
        query = "--print-ontology" if args.print_ontology else "--list-ontology-packs"
        # After the load, so an --ontology file that fails validation still
        # exits 2: a document that did not load cannot be printed. Before
        # derive(), so printing the vocabulary never needs the Wirelog runtime
        # -- the caller reaching for this is usually the one whose fact was
        # just rejected, and rejecting it again would be useless.
        #
        # A successful run that selects nothing. Callers are told to branch on
        # the exit code, so exit 0 no longer implies a plan; both shipped
        # contracts say so, and the document carries no `selected` key.
        if args.decision_log is not None:
            # f704f69 decided that a supplied --decision-log is never dropped
            # in silence. There is no selection to record here, so say that
            # rather than leave the caller believing a trace was written.
            print(
                f"decision log not written: {query} selects nothing to record",
                file=sys.stderr,
            )
        if args.graph is not None:
            print(
                f"graph not written: {query} selects nothing to graph",
                file=sys.stderr,
            )
        if args.list_ontology_packs:
            document = {"packs": list_builtin_packs()}
            if args.text:
                for pack in document["packs"]:
                    print(f"{pack['id']}: schema {pack['schema_version']}; surfaces: {', '.join(pack['surfaces'])}")
            else:
                print(json.dumps(document, indent=2, sort_keys=True))
            return 0
        document = (ontology or DEFAULT_ONTOLOGY).to_dict()
        if args.text:
            # `relation: left -> right`, one row per line. No term can contain
            # a space, ':' or '>' -- ontology._TERM_PATTERN forbids them -- so
            # the line splits unambiguously. Relations in sorted order, so text
            # and JSON agree. This form is for reading and grepping; JSON is
            # the surface to parse.
            for relation in sorted(document):
                for left, right in document[relation]:
                    print(f"{relation}: {left} -> {right}")
        else:
            print(json.dumps(document, indent=2, sort_keys=True))
        return 0

    try:
        derivations = derive(args.touches, args.scope, ontology)
    except ValueError as exc:
        # An undeclared surface or scope is bad input, not a dead runtime. The
        # message names the relation to declare in but not the values it
        # accepts, and a supplied TBox controls how many there are, so point at
        # the flag that prints them rather than growing the message.
        #
        # This decorates every ValueError derive() raises. Today those are
        # exactly the two vocabulary errors in ontology.derive(); a third kind
        # would silently acquire a remedy that does not fit, so check here
        # before adding one.
        # Carry --ontology through: without it the hint sends a caller whose
        # custom TBox rejected them to read the bundled default, which is
        # worse than no hint because it looks authoritative.
        printer = "--print-ontology"
        if args.ontology:
            # `--ontology=<path>`, not a separate argument: a path beginning
            # with `-` is a legal filename that argparse would read as another
            # option, and no amount of quoting fixes that because the shell is
            # not what breaks. The `=` form is unambiguous and all three shells
            # pass it through.
            printer = f"--ontology={_quote_path(args.ontology)} --print-ontology"
        if args.ontology_pack:
            pack_flags = " ".join(f"--ontology-pack={_quote_path(name)}" for name in args.ontology_pack)
            printer = f"{pack_flags} {printer}"
        parser.error(f"{exc}; {HINT_PREFIX}{printer}{HINT_SUFFIX}")
    except Exception as exc:
        # Loading libwirelog fails here before the selector is ever reached.
        # Routing it to parser.error would exit 2 with empty stdout, which a
        # caller reads as "no plan" rather than "no runtime".
        return _fail(args, "selector_unavailable", str(exc))

    try:
        inferred = {item.request_property for item in derivations}

        if request_text or args.property or inferred:
            properties = (
                set(classify_request(request_text).properties) if request_text else set()
            )
            facts = RequestFacts.from_properties(
                properties.union(args.property).union(inferred)
            )
        else:
            facts = RequestFacts()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    try:
        plan = select_plan(facts)
    except HarnessError as exc:
        # A harness defect is not a dead runtime, and it must not be reported
        # as one: the caller's remedy is to fix the harness, not the
        # environment. An unmapped subclass still gets a truthful kind rather
        # than borrowing the runtime message.
        kind = KIND_BY_EXCEPTION.get(type(exc), "harness_error")
        return _fail(args, kind, str(exc))
    except Exception as exc:
        return _fail(args, "selector_unavailable", str(exc))

    # Print the plan before recording it, so an unwritable log cannot suppress
    # a plan the selector already computed.
    if args.text:
        if composition.packs:
            print("ontology_composition: " + json.dumps(composition.to_dict(), sort_keys=True))
        if not model_config.is_empty:
            print("models: " + json.dumps(model_config.to_dict(), sort_keys=True))
        for item in derivations:
            print(f"    {item.request_property} <= {item.source} # {' -> '.join(item.path)}")
        for skill in plan.selected:
            print(f"{skill.order:03d} {skill.skill_id} # {skill.reason}")
        # A blocked skill never runs, so numbering it would assert a step that
        # does not execute. Omitting these lines left a dropped gate as an
        # unexplained gap in the step numbers.
        for skill in plan.blocked:
            print(f"blocked: {skill.skill_id} # {skill.reason}")
    else:
        print(json.dumps(plan_to_dict(plan, derivations, composition, model_config), indent=2, sort_keys=True))

    if not model_config.is_empty:
        _record(args.decision_log, append_decision_record, plan, derivations, composition, model_config)
    elif composition.packs:
        _record(args.decision_log, append_decision_record, plan, derivations, composition)
    else:
        _record(args.decision_log, append_decision_record, plan, derivations)
    _graph(args, ontology or DEFAULT_ONTOLOGY, plan, derivations)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
