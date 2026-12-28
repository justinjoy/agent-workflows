from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

from agent_workflows_harness import cli
from agent_workflows_harness.registry import SKILL_BY_ID, SKILLS


ROOT = Path(__file__).resolve().parents[1]
# The prose each selector failure kind uses in the termination contract. Kept
# beside the kinds themselves so a new kind cannot be added without deciding how
# a coordinator is told to end that run.
TERMINATION_PHRASE_BY_KIND = {
    "selector_unavailable": "an unavailable runtime",
    "rule_conflict": "a rule conflict",
    "harness_error": "a harness defect",
}
EXPECTED_ATOMIC_SKILLS = {
    "validate-security",
    "validate-data-change",
    "validate-deployment",
    "classify-change-risk",
    "commit-atomic-change",
    "create-implementation-plan",
    "critique-plan",
    "implement-atomic-change",
    "inspect-repository",
    "report-result",
    "review-diff",
    "run-broad-tests",
    "run-focused-tests",
    "validate-final-design",
    "validate-final-risks",
}


# House rule these contract tests kept violating, in six forms across one
# change: `Ontology.from_dict({})` satisfying "it loads"; a set compared against
# the thing that populated it; three fence patterns whose captured-block list
# was empty so the loop body never ran; argparse's --help dump and its usage
# line, both produced from flag *registration* rather than from the text under
# test; and one alias of an action standing in for every argument the parser
# accepts.
#
# A presence assertion is only as strong as the proof that its haystack would
# fail the assertion if the behavior under test were deleted -- and the proof
# is deleting the behavior and watching it go red. Deriving a haystack instead
# of hardcoding it is right, but it moves the failure from loud to silent, so
# a derived haystack owes a guard that it is non-empty and actually derived.


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _flat(text: str) -> str:
    """Collapse whitespace so phrase assertions survive a paragraph reflow."""

    return " ".join(text.split())


def test_atomic_skills_exist_in_plugin_layout():
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    actual = {path.parent.name for path in skill_root.glob("*/SKILL.md")}

    assert EXPECTED_ATOMIC_SKILLS <= actual


def test_implementation_skill_resolves_installed_harness_forms():
    skill = _flat(
        (
            ROOT / "plugins" / "dev-workflows" / "skills" / "implementation-skill" / "SKILL.md"
        ).read_text(encoding="utf-8")
    )

    assert "Wirelog-based implementation harness" in skill
    assert "evaluates Wirelog rules through PyreWire" in skill
    assert "<workspace>/.venv/bin/agent-workflows-harness" in skill
    assert "<workspace>/.venv/Scripts/agent-workflows-harness.exe" in skill
    assert "python -m agent_workflows_harness.cli" in skill
    assert "bare command is absent from `PATH`" in skill


def test_copilot_plugin_launcher_is_executable_and_uses_plugin_relative_paths():
    launcher = ROOT / "plugins" / "dev-workflows" / "bin" / "agent-workflows-harness"

    assert launcher.is_file()
    # A repository install receives the mode git records, which a Windows
    # checkout cannot express on disk; the filesystem bit is only observable
    # on POSIX.
    rel = launcher.relative_to(ROOT).as_posix()
    staged = subprocess.run(
        ["git", "ls-files", "-s", "--", rel],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert staged, f"git does not track {rel}; its shipped mode is unobservable"
    assert staged[0] == "100755", f"{rel} is staged as {staged[0]}, not executable"
    if os.name == "posix":
        assert launcher.stat().st_mode & 0o111
    contents = launcher.read_text(encoding="utf-8")
    assert 'root=$(cd "$here/../../.." && pwd)' in contents
    assert 'exec "$venv" "$@"' in contents
    assert "python3 -m agent_workflows_harness.cli" in contents


def test_implementation_skill_requires_review_consensus_before_commit():
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )
    commit = _flat(
        (skill_root / "commit-atomic-change" / "SKILL.md").read_text(encoding="utf-8")
    )

    assert (
        "Every code change, including documentation-only and trivial changes"
        in implementation
    )
    assert "Reviewer, Architect, and Critic approve the same candidate" in implementation
    assert "Stage only" in implementation
    assert "approved paths and hunks" in implementation
    assert "without `-a`, `--amend`, or `--no-verify`" in commit
    assert "Require a completely clean real index" in commit
    assert "without unstaging or repairing it" in commit
    assert "approved_candidate_tree" in commit
    assert "require `commit^{tree}` to equal" in commit
    assert "all three verified tree IDs" in commit

    gate_skills = (
        "run-focused-tests",
        "run-broad-tests",
        "review-diff",
        "validate-final-design",
        "validate-final-risks",
    )
    for skill_id in gate_skills:
        contract = _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
        assert "approved_candidate_tree" in contract

    review = _flat((skill_root / "review-diff" / "SKILL.md").read_text(encoding="utf-8"))
    assert "output must echo" in review
    assert "approved candidate path set" in review
    assert "content digest reviewed" in review


def test_gate_outcomes_must_reach_the_final_report():
    # This is a staleness tripwire, not a semantic gate: it proves the reporting
    # contract still names every gate artifact, not that the prose demands them.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    report = _flat((skill_root / "report-result" / "SKILL.md").read_text(encoding="utf-8"))
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )

    # Derive the artifact names from the registry so renaming a skill output
    # cannot leave the reporting contract silently stale. The two explicit names
    # guard the skill_id set itself: a typo there would empty the loop silently.
    gate_outputs = {
        SKILL_BY_ID[skill_id].output
        for skill_id in (
            "create-implementation-plan",
            "critique-plan",
            "review-diff",
            "validate-final-design",
            "validate-final-risks",
        )
    }
    assert {"architect_validation", "critic_validation"} <= gate_outputs

    for document in (report, implementation):
        for output in gate_outputs:
            assert output in document
        # `approved_candidate_tree` is a commit-gate term, not a registry output.
        assert "approved_candidate_tree" in document
        assert "blocked skills and their rule reasons" in document
        assert "single-judge mode" in document

    assert "on every termination of the run" in report
    assert "Never end a rejected run silently." in report
    assert "on every termination of the run" in implementation
    assert "omitting its verdict is a silent termination, not a completed run." in (
        implementation
    )

    for skill_id in ("validate-final-design", "validate-final-risks"):
        contract = _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
        assert "`verdict` of `approved` or `blocked`" in contract
        assert "it never ends the run silently" in contract


def test_every_selector_failure_kind_terminates_through_the_final_report():
    # The idle failure mode is a run that acts and then answers nothing. A
    # selector exit that yields no plan is the cheapest way to reach it, so
    # every such exit must be documented as a termination that still reports.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )
    report = _flat((skill_root / "report-result" / "SKILL.md").read_text(encoding="utf-8"))

    # Adding a kind to the CLI without a termination phrase fails here first.
    assert set(TERMINATION_PHRASE_BY_KIND) == set(cli.EXIT_BY_KIND)

    # Scope the phrase to the sentence that actually carries the obligation.
    # A whole-file check passes as soon as the kind is named anywhere -- and it
    # did: `harness_error` reached the exit list while the list of terminations
    # requiring a report still omitted it.
    lists = {}
    for name, document in (("implementation", implementation), ("report", report)):
        found = re.search(
            r"not only after a successful commit\. (.*?) (?:each )?still terminates "
            r"the run",
            document,
        )
        assert found, f"{name} no longer lists the terminations that require a report"
        lists[name] = found.group(1)

    for kind, phrase in TERMINATION_PHRASE_BY_KIND.items():
        assert f"exit `{cli.EXIT_BY_KIND[kind]}`, `{kind}`" in implementation, kind
        for name, termination_list in lists.items():
            assert phrase in termination_list, (name, kind, phrase)

    assert "Report the conflict through `report-result` and stop." in implementation
    assert "Producing no plan is never a reason to stop without responding." in (
        implementation
    )
    for document in (implementation, report):
        assert "`error.kind` and exit code when the run produced no plan" in document


# The delivery clause every dispatched role skill carries, generic across roles.
# Membership in this set is what the workflow's own dispatch sentences are
# cross-checked against.
DELIVERY_CLAUSE = "is a failed dispatch and its work is lost"
# Qualifiers that turn an obligation into advice. Every contract assertion here
# is a substring check, so a hedge in front of a rule leaves the substrings
# matching while the rule stops binding -- demonstrated, not assumed. Shared so
# every test that pins a rule bans them, rather than whichever one remembered.
HEDGES = (
    "where practical",
    "where possible",
    "when convenient",
    "where convenient",
    "prefer",
    "should ordinarily",
    "except where no other assignment",
    "where the host allows",
)
# Which workflow pass owns each dispatch. Keyed by heading text rather than
# heading number, so renumbering the workflow does not break it, and required
# below to equal the set derived from the contract, so it cannot go stale.
DISPATCHING_PASS_BY_SKILL = {
    "create-implementation-plan": "Architect Pass",
    "critique-plan": "Critic Pass",
    "review-diff": "Reviewer Pass",
    "validate-final-design": "Architect and Critic Validation",
    "validate-final-risks": "Architect and Critic Validation",
}
# Host mechanisms that must never reach a shipped contract: the same files go to
# Claude, Codex, Gemini, and Antigravity. Bare "Task" is deliberately absent --
# it would fire on ordinary prose, and a tripwire that cries wolf gets deleted.
HOST_MECHANISM_TOKENS = ("SendMessage", "subagent_type", 'to: "main"')


def _section(document: str, heading: str) -> str:
    """The flattened text of one section, up to the next heading of its level or above.

    Stopping only at the same level makes the last section of its depth swallow
    everything after it, so an assertion scoped to that section would pass on
    text living somewhere else entirely -- the whole-file check this helper
    exists to replace. A deeper heading does not end the section: a subsection
    belongs to its parent.
    """

    level = heading.split(" ", 1)[0]
    at = document.find(heading)
    if at == -1:
        # Return empty rather than raising, so the caller's assertion message
        # about the missing heading is the one that actually fires.
        return ""
    rest = document[at + len(heading) :]
    stops = [
        found
        for depth in range(1, len(level) + 1)
        if (found := rest.find(f"\n{'#' * depth} ")) != -1
    ]
    return _flat(rest[: min(stops)] if stops else rest)


def _roles_declaring_delivery(skill_root) -> set[str]:
    """Registry skills whose own contract carries the delivery clause."""

    return {
        skill_id
        for skill_id in SKILL_BY_ID
        if (skill_root / skill_id / "SKILL.md").is_file()
        and DELIVERY_CLAUSE
        in _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
    }


def _dispatch_sections(raw: str) -> dict[str, set[str]]:
    """Numbered workflow passes that dispatch, and the roles each one names.

    Keyed by heading, so the positional fact survives: which pass dispatches
    which role. A flat set alone would stop noticing a dispatch sentence that
    drifted out of its own pass, which is what the removed hand-written
    heading map used to catch.
    """

    assert _section(raw, "## Workflow"), "the contract no longer has a Workflow section"

    skill_id_by_output = {skill.output: skill.skill_id for skill in SKILLS}
    sections = {}
    # Numbered `### N.` headings exist only under `## Workflow`. `coordinator
    # holds` also appears in Agent Use, where it names no artifact today;
    # scanning passes rather than the whole file keeps that from poisoning the
    # set if an example is ever added there.
    # The token run stops at the first word that is not a backticked name, so
    # `approved_candidate_tree` in "echoing the ..." is not swallowed and no
    # allowlist is needed -- an allowlist here would be an escape hatch that
    # every future non-artifact token gets appended to.
    for heading in re.findall(r"\n(### \d+\. [^\r\n]+)", raw):
        skills = set()
        for names in re.findall(
            r"coordinator holds ((?:`\w+`)(?:(?:,| and) `\w+`)*)",
            _section(raw, heading),
        ):
            for token in re.findall(r"`(\w+)`", names):
                assert token in skill_id_by_output, f"unknown delivery artifact: {token}"
                skills.add(skill_id_by_output[token])
        if skills:
            sections[heading] = skills
    return sections


def _roles_dispatched_by_the_workflow(raw: str) -> set[str]:
    """Registry skills the workflow dispatches, read off the contract itself."""

    return {
        skill_id
        for skills in _dispatch_sections(raw).values()
        for skill_id in skills
    }


def test_the_workflow_and_the_role_skills_agree_on_who_is_dispatched():
    # Two independently maintained lists used to encode this, so a role could be
    # added to one and missed by the other and nothing failed. Derive both sides
    # and require them equal: rewording a dispatch sentence shrinks one side,
    # adding a role skill clause without a dispatch sentence grows the other,
    # and either fails loudly. Deriving one side FROM the other would instead
    # make the check a tautology that can only shrink in silence.
    #
    # Residual hole, unclosable without a registry field: a new dispatched role
    # with no matching `coordinator holds \`x\`` sentence AND no clause in its
    # own skill is invisible to both. A paraphrased sentence counts as absent
    # here, so the escape needs two independent omissions -- copying a sibling
    # role skill, which is how these get written, grows one side and fails.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")

    declaring = _roles_declaring_delivery(skill_root)
    dispatched = _roles_dispatched_by_the_workflow(raw)

    assert declaring, "no role skill carries the delivery clause"
    assert dispatched, "the workflow names no dispatched role"
    # Membership alone is circular once both sides are derived, and a count of
    # dispatching passes is too weak -- a sentence moving between two passes
    # that both already dispatch keeps the count. Pin which pass owns which
    # dispatch instead. This map is hand-written, but unlike the two it
    # replaced it cannot drift silently: the assertion below requires it to
    # equal the derived set. Keyed by heading text, not number, so renumbering
    # the workflow does not break it.
    sections = _dispatch_sections(raw)
    assert set(DISPATCHING_PASS_BY_SKILL) == dispatched, (
        f"the recorded dispatching passes {sorted(DISPATCHING_PASS_BY_SKILL)} do not "
        f"match the roles the workflow dispatches {sorted(dispatched)}"
    )
    for skill_id, pass_name in DISPATCHING_PASS_BY_SKILL.items():
        owning = [heading for heading in sections if pass_name in heading]
        assert len(owning) == 1, (
            f"{skill_id} should be dispatched by exactly one {pass_name!r}, "
            f"found {owning} among {sorted(h.strip() for h in sections)}"
        )
        assert skill_id in sections[owning[0]], (skill_id, owning[0].strip())
    assert declaring == dispatched, (
        f"role skills declaring delivery {sorted(declaring)} do not match the roles "
        f"the workflow dispatches {sorted(dispatched)}"
    )


def test_section_slicing_stops_at_the_next_heading_of_the_same_level_or_above():
    document = "## A\nalpha\n### A1\nbeta\n## B\ngamma\n"

    # A subsection belongs to its parent.
    assert _section(document, "## A") == "alpha ### A1 beta"
    # A trailing subsection must not swallow what follows its parent.
    assert _section(document, "### A1") == "beta"
    assert _section(document, "## B") == "gamma"


def test_the_contract_requires_confirmed_delivery_of_every_role_artifact():
    # A role that finishes without its output reaching the coordinator is the
    # dispatch-layer form of the silent termination this contract exists to
    # prevent: the work is done and then lost. This is a staleness tripwire --
    # there is no dispatch runtime to exercise, so it can only prove the
    # contract still states the obligation, not that a coordinator obeys it.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    implementation = _flat(raw)
    report = _flat((skill_root / "report-result" / "SKILL.md").read_text(encoding="utf-8"))

    dispatched = _roles_dispatched_by_the_workflow(raw)
    artifacts = {SKILL_BY_ID[skill_id].output for skill_id in dispatched}
    # Guards the derivation itself: a broken regex would empty every loop below.
    assert {"implementation_plan", "review_findings"} <= artifacts

    agent_use = _section(raw, "## Agent Use and Degraded Mode")
    assert agent_use, "the contract no longer has an Agent Use and Degraded Mode section"

    # Assert inside the sentence carrying each obligation, not anywhere in the
    # file: every artifact name below already appears in the reporting list, so
    # a whole-file membership check would pass on a contract that says nothing.
    assert "Confirm receipt before treating any dispatched pass as complete." in agent_use
    assert (
        "without the coordinator holding its artifact is a failed dispatch, not a "
        "completed pass" in agent_use
    )
    assert "Re-dispatch a failed role at most once, and only when something material" in (
        agent_use
    )
    assert "degrade that role alone and keep every other role independent" in agent_use
    # Degrading a role must name an action. Left undefined, the only reading
    # that is an action is absorbing the role, which is what the pairing rule
    # forbids -- the contract would say do X and not-X in one breath, and an
    # agent would take the convenient branch and self-review.
    assert "Degrading a role means the coordinator runs that skill itself" in agent_use
    assert "must not do that while it already holds the other side" in agent_use
    # The exit that keeps that from being a deadlock.
    assert "stop the run as blocked and report it through `report-result`" in agent_use
    # The substance floor: an artifact that echoes nothing it judged is not
    # evidence, so requiring delivery cannot be satisfied by a rubber stamp.
    assert "echoes the identifiers its skill requires" in agent_use
    # Host-wide unavailability used to keep its own, broader rule: the whole
    # workflow degraded and the coordinator ran every gate. That is retired --
    # a run with no independent agent now stops rather than approving its own
    # work -- so what is pinned here is the replacement, not the old branch.
    assert "no independent agent is available in the host at all" in agent_use
    assert "stop the run as blocked and report it" in agent_use
    # The floor is only as strong as what each role skill mandates, so the
    # contract has to require that every dispatched role mandates something.
    assert "must therefore require at least one such identifier" in agent_use
    # And it must say plainly what these floors are not, or a later reader
    # mistakes them for authentication and builds on that.
    assert "None of these is unforgeable" in agent_use
    assert "not to authenticate the work" in agent_use

    # Each dispatched role skill must actually carry an identifier requirement.
    # Semantic checking is impossible -- the identifier differs per role -- so
    # this pins the per-role floor sentence and nothing stronger.
    floors = {
        "create-implementation-plan": "must name the concrete repository paths",
        "critique-plan": "must name the plan elements it examined",
        "review-diff": "content digest reviewed",
        "validate-final-design": "`approved_candidate_tree` ID being judged",
        "validate-final-risks": "`approved_candidate_tree` ID being judged",
    }
    assert set(floors) == dispatched, "a dispatched role has no recorded substance floor"
    for skill_id, phrase in floors.items():
        contract = _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
        assert phrase in contract, skill_id

    # Re-asserting that a pass names its own artifact would be circular here --
    # the derivation reads exactly those sentences. The non-circular half, that
    # the sentences stay spread across the passes that own them, is asserted by
    # test_the_workflow_and_the_role_skills_agree_on_who_is_dispatched.

    # Detecting a lost dispatch is worthless if the user is never told, and a
    # report with no producer per artifact reads identically whether the gate
    # ran independently or the coordinator quietly wrote it.
    for document in (implementation, report):
        assert "every role dispatch that delivered no artifact" in document
        assert "which roles ran degraded as a result" in document
        assert "which agent produced each role artifact" in document
        assert "`coordinator, degraded`" in document

    # Portability: the mechanism is one host's, the contract is four hosts'.
    shipped = list((ROOT / "plugins").rglob("SKILL.md"))
    shipped += list((ROOT / "plugins").rglob("agents/*.yaml"))
    assert len(shipped) > len(dispatched), "no shipped contracts found"
    for path in shipped:
        text = path.read_text(encoding="utf-8")
        for token in HOST_MECHANISM_TOKENS:
            assert token not in text, f"{path.name} names a host mechanism: {token}"


def test_every_dispatched_role_skill_states_that_producing_is_not_delivering():
    # Agent Use binds the coordinator, which is the side that did not fail. A
    # dispatched role reads only its own atomic skill, and these skills are also
    # invocable directly, so the clause is conditioned on being dispatched
    # rather than asserting a coordinator always exists.
    #
    # Iterates the roles the workflow says it dispatches, and asserts the
    # artifact-specific wording -- which is stricter than the generic clause the
    # dispatched-set agreement test matches on, so this is not a tautology.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")

    for skill_id in sorted(_roles_dispatched_by_the_workflow(raw)):
        contract = _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
        artifact = SKILL_BY_ID[skill_id].output
        assert (
            f"When a coordinator dispatched this skill, producing `{artifact}` is "
            "not delivering it" in contract
        ), skill_id
        assert "is a failed dispatch and its work is lost" in contract, skill_id
        # Without this the clause is wrong under direct invocation, where the
        # caller is the coordinator and there is nothing to return to.
        assert "Under direct invocation the caller is the coordinator" in contract, skill_id


NON_JUDGING_DISPATCHED_ROLES = frozenset(
    # Dispatched, but they return proposals rather than verdicts on the
    # candidate. A new dispatched role must be classified here or the judgment
    # set below changes shape and this test says so.
    {"create-implementation-plan", "critique-plan"}
)


def test_no_agent_judges_an_artifact_it_produced():
    # Stated over the subject of judgment, not over "a candidate". That is what
    # makes plan-author != plan-critic absolute -- critique-plan's subject IS
    # the plan -- while leaving final validation surrenderable, since its
    # subject is the candidate and the critique is only an input. Broader and
    # single-judge mode becomes impossible; narrower and planning falls back to
    # a preference, which is the defect issue #5 was opened on.
    #
    # Staleness tripwire: there is no dispatch runtime here, so this proves the
    # contract states the obligation, never that a coordinator obeys it.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    agent_use = _section(raw, "## Agent Use and Degraded Mode")
    assert agent_use, "the contract no longer has an Agent Use and Degraded Mode section"

    judging = _roles_dispatched_by_the_workflow(raw) - NON_JUDGING_DISPATCHED_ROLES
    assert judging == {"review-diff", "validate-final-design", "validate-final-risks"}, (
        "the set of dispatched passes that judge the candidate changed; classify "
        "the new role in NON_JUDGING_DISPATCHED_ROLES or update this set"
    )
    for skill_id in judging:
        assert f"`{skill_id}`" in agent_use, skill_id

    assert "No agent judges an artifact it produced." in agent_use
    # The half that must stay absolute, named by its own artifact.
    assert "producer of an `implementation_plan` never holds `critique-plan`" in agent_use
    # The generality fix: the rule is about who ends up holding both, not about
    # how they got there.
    assert "by dispatch or by degradation" in agent_use

    # State-form, so the report can be checked against it, and auditable, so
    # "never by choice" is not a claim about a mental state. Without the second
    # clause the obligation reads as a preference and licenses exactly the
    # same-agent-holds-both case this exists to forbid.
    assert "no single agent holds both `validate-final-design` and" in agent_use
    assert "admit no assignment that separates them" in agent_use
    assert "never taken by choice" in agent_use
    assert "name the assignment that could not be constructed" in agent_use
    # Decided up front, or a greedy dispatch order manufactures a true
    # "no assignment exists" and reports the collapse as unavoidable.
    assert "Fix the assignment before the first dispatch" in agent_use

    # The rule must precede the degradation paragraph. Widening the existing
    # coordinator sentence in place satisfies a membership check and fails this.
    assert agent_use.index("No agent judges an artifact it produced.") < agent_use.index(
        "Degrading a role means the coordinator runs that skill itself"
    )

    # Every guarantee single-judge mode gives up, not just the headline one.
    for surrender in (
        "The design verdict and the risk verdict come from one mind.",
        "validates risks against a critique it wrote",
        "Both final validations read review findings it wrote.",
        "independently critiqued but not independently authored",
        "cleared the plan at `critique-plan` before reviewing and validating",
    ):
        assert surrender in agent_use, surrender

    # Everything above is a substring check, so a hedge inserted in front of
    # either rule leaves all of them matching while the rule becomes advice.
    # That was demonstrated, not assumed: prefixing both halves with a
    # qualifier keeps the whole suite green. This does not close the gap -- no
    # substring test can, and these tests never prove a coordinator obeys the
    # contract, only that the contract says it -- but it puts the cost above
    # one adjective.
    for hedge in HEDGES:
        assert hedge not in agent_use.lower(), hedge


def test_the_planning_passes_do_not_contradict_single_judge_mode():
    # One policy written in three places, with the older writings left behind,
    # is the defect this whole issue was opened on. The Agent Use section says
    # the coordinator authors the plan in single-judge mode; the two planning
    # passes and the docs must not still describe the assignment it reverses.
    #
    # Staleness tripwire: proves the three writings agree, not that a
    # coordinator follows any of them.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")

    architect = _section(raw, "### 3. Architect Pass")
    critic = _section(raw, "### 4. Critic Pass")
    assert architect and critic, "the planning passes were renamed or removed"

    # The Architect Pass still opens by asking for an independent agent, which
    # is right for two or more. It must name the case that reverses it.
    assert "In `single-judge mode` the coordinator writes the plan itself" in architect
    # The Critic Pass must not assume an Architect agent wrote the plan, and
    # must say why it is the pass that stays independent.
    assert "challenge the plan, whoever wrote it" in critic
    assert "never goes to the agent that produced the plan" in critic
    # Pin the imperative, not just the claim. A hedge blacklist cannot enumerate
    # every qualifier -- "where the host allows it" defeats one and reads fine --
    # so weakening `must` here has to break a substring rather than dodge a list.
    assert "it is the one that must stay independent" in critic
    assert "the Architect plan" not in critic, (
        "the Critic Pass still assumes an Architect agent authored the plan"
    )

    # The docs state the same three separations. The first two are absolute and
    # must not be written as preferences beside an absolute rule.
    doc = _flat((ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8"))
    assert "The plan's author never critiques it" in doc
    assert "The Implementer never reviews or validates its own candidate" in doc
    assert "This is the one of these three a run may lose" in doc
    for stale in (
        "Architect and Critic should be independent",
        "Implementer and Reviewer should be independent",
    ):
        assert stale not in doc, stale

    # Same countermeasure as the rule test next door, for the same reason: the
    # assertions above are substrings, so hedging all three obligations leaves
    # every one of them matching while the policy becomes advice. That is
    # issue #5's defect -- policy stated as preference -- reintroduced with the
    # tripwire green, and it was demonstrated against this test before the ban
    # was added here.
    for hedge in HEDGES:
        assert hedge not in critic.lower(), hedge
        assert hedge not in _flat(_section(raw, "### 3. Architect Pass")).lower(), hedge
    bullets = doc[doc.index("The workflow depends on separation between roles:") :][:1200]
    for hedge in HEDGES:
        assert hedge not in bullets.lower(), hedge


def test_role_dispatch_inherits_the_session_model_by_default():
    skill = ROOT / "plugins/dev-workflows/skills/implementation-skill/SKILL.md"
    agent_use = _flat(_section(skill.read_text(encoding="utf-8"), "## Agent Use and Degraded Mode"))
    assert (
        "omit the model override so the subagent inherits the coordinator's "
        "current model unless the user explicitly requests a different model."
        in agent_use
    )


def test_configured_models_and_coordinator_mismatch_are_contracted():
    skill_root = ROOT / "plugins/dev-workflows/skills"
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )
    agent_use = _flat(
        _section(
            (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8"),
            "## Agent Use and Degraded Mode",
        )
    )
    report = _flat((skill_root / "report-result" / "SKILL.md").read_text(encoding="utf-8"))

    assert "`models.roles.<role>` -> `models.subagent` -> inherit" in agent_use
    assert "continue the run without blocking and record the mismatch as a warning in `report-result`" in agent_use
    assert "coordinator model mismatch warning" in implementation
    assert "models.coordinator" in report


def test_the_contract_establishes_agent_capacity_before_the_first_dispatch():
    # Knowing the count up front is what turns a derivable dead end into a stop
    # before the work exists. Staleness tripwire, as above.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    implementation = _flat(raw)
    report = _flat((skill_root / "report-result" / "SKILL.md").read_text(encoding="utf-8"))
    agent_use = _section(raw, "## Agent Use and Degraded Mode")
    assert agent_use, "the contract no longer has an Agent Use and Degraded Mode section"

    # Bound into the existing pre-dispatch sentence as one string. `before the
    # first dispatch` already occurred on its own before this change, so a bare
    # assertion on it would have been green against the unmodified contract.
    assert (
        "Identify how a dispatched role's output actually reaches the coordinator, "
        "and how many independent agents the host can provide, before the first "
        "dispatch" in agent_use
    )
    # The rule has to read before the number, or the number can be edited and
    # stay internally consistent with a contract that no longer means it.
    requirement = "one independent agent to hold the judgment gates the selected plan requires"
    assert requirement in agent_use
    assert agent_use.index(requirement) < agent_use.index("one and two respectively")
    # The fail-closed path selects every gate, so it is the strictest case here,
    # not an exemption from it.
    assert "the fail-closed non-trivial plan when the runtime could not run" in agent_use
    assert "stop the run as blocked before editing" in agent_use

    # A capacity stop yields no gate verdict, so report-result's closing
    # paragraph -- conditioned on one -- never catches it. It has to be a listed
    # termination and a named report item, in both documents or it ships in one.
    for name, document in (("implementation", implementation), ("report", report)):
        listed = re.search(
            r"not only after a successful commit\. (.*?) (?:each )?still terminates the run",
            document,
        )
        assert listed, f"{name} no longer lists the terminations that require a report"
        assert "no independent agent to hold the judgment gates" in listed.group(1), name
        assert (
            "the independent-agent count the host offered and the judgment gates it "
            "could not place" in document
        ), name

    doc = _flat((ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8"))
    assert "how many independent agents the host can provide, before the first dispatch" in doc
    # Accurate cost: such a host still runs and still reports. It cannot commit.
    assert "can no longer reach a commit through this harness" in doc


def test_final_validation_waits_for_and_adjudicates_the_review():
    # Final validation judges the Reviewer's review, so dispatching it alongside
    # the Reviewer leaves it nothing to judge -- and a coordinator did exactly
    # that while every gate named the same candidate, because nothing ordered
    # them. Staleness tripwire, as above: it proves the contract states the
    # barrier and the rulings, never that a coordinator obeys them.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    raw = (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    reviewer = _section(raw, "### 7. Reviewer Pass")
    final = _section(raw, "### 8. Architect and Critic Validation")
    agent_use = _section(raw, "## Agent Use and Degraded Mode")
    assert reviewer and final and agent_use, "a workflow section was renamed or removed"

    assert "Final validation starts only after this pass is complete" in reviewer
    # The barrier, scoped to the pass it governs.
    assert (
        "Do not dispatch either final gate until the coordinator has received "
        "`review_findings` echoing the same `approved_candidate_tree`" in final
    ), "the final gates are no longer ordered after the review"
    assert "Dispatching a final gate alongside `review-diff`" in final
    assert "is an ordering violation, not a speed-up" in final
    assert "Give each the raw `review_findings` together with the exact candidate." in final
    # Agent Use is the section every pass defers to, so it must not read as
    # licensing an up-front dispatch of every role.
    assert "Fixing the assignment is not dispatching" in agent_use
    assert "never start before the coordinator has received `review_findings`" in agent_use

    # What the final gates judge, and the limits on overruling the Reviewer.
    assert "Architect and Critic adjudicate every finding the Reviewer marked `blocking`" in final
    assert "outside a role's focus records it as upheld" in final
    assert "A blocking finding clears only when both gates overrule it" in final
    assert "which then counts as upheld and clears only through a fix" in final
    # The author of the findings never overrules them, whatever the agent
    # count -- not only in single-judge mode, where it is merely forced.
    assert "The agent that wrote `review_findings` must not overrule them" in final
    assert "records every blocking finding as upheld" in final
    # A gate in a fresh context cannot know it wrote the findings; only the
    # coordinator can, so the obligation to act on that is the coordinator's.
    assert "say so in that gate's dispatch, and count any overrule it returns as upheld" in final
    assert "the agent holding `review-diff` holds neither final gate" in agent_use
    assert "overruling a blocking finding was unavailable" in agent_use
    # The capacity count must admit what that separation costs, or a
    # coordinator budgets two agents believing every guarantee holds.
    assert "Keeping every guarantee takes a third, which keeps `review-diff` apart" in agent_use
    assert (
        "The agent that wrote `review_findings` never overrules them at final "
        "validation, by dispatch or by degradation." in agent_use
    )
    # The review is an input on every path, not only when no plan was selected.
    no_plan = re.search(r"When planning or plan critique was not selected, ([^.]*)\.", final)
    assert no_plan, "the no-plan input list was reworded"
    assert "review" not in no_plan.group(1)
    # A premature dispatch has a stated recovery, bounded like any re-dispatch.
    assert "returns `blocked` for that reason alone" in final
    assert "re-dispatch that gate once" in final
    assert "That re-dispatch does not spend the failed-dispatch retry." in final
    assert "A second such block from the same gate for the same candidate stops" in final

    review = _flat((skill_root / "review-diff" / "SKILL.md").read_text(encoding="utf-8"))
    assert "Mark every finding `blocking` or `non-blocking`." in review
    assert "The review carries no verdict of its own" in review

    rulings = "each finding the Reviewer marked `blocking`, upheld or overruled, with its reason"
    for skill_id, artifact in (
        ("validate-final-design", "architect_validation"),
        ("validate-final-risks", "critic_validation"),
    ):
        contract = _flat((skill_root / skill_id / "SKILL.md").read_text(encoding="utf-8"))
        assert "Always adjudicate `review_findings`." in contract, skill_id
        assert "return `blocked` for that reason alone" in contract, (
            f"{skill_id} no longer refuses to judge without the review"
        )
        assert "for that reason alone and judge nothing else" in contract, skill_id
        assert (
            "If you wrote these `review_findings`, record every blocking finding as upheld."
            in contract
        ), skill_id
        # In the output list, not merely named somewhere in the file.
        assert rulings in contract, skill_id
        assert contract.index(f"Output `{artifact}` covering:") < contract.index(rulings), skill_id
        assert "any upheld blocking finding makes the verdict `blocked`" in contract, skill_id
        for hedge in HEDGES:
            assert hedge not in contract.lower(), (skill_id, hedge)

    # The commit gate must accept a finding both gates overruled, or the
    # adjudication above deadlocks against it.
    commit = _flat((skill_root / "commit-atomic-change" / "SKILL.md").read_text(encoding="utf-8"))
    assert "overruled by both Architect and Critic" in commit
    assert "independent review has no blocking findings" not in commit

    for hedge in HEDGES:
        assert hedge not in final.lower(), hedge
        assert hedge not in reviewer.lower(), hedge


def test_whole_workflow_degradation_is_retired_from_every_shipped_contract():
    # The coordinator running every gate on its own change produced approvals
    # nobody independent had given. Retiring it is only real if no shipped
    # contract still offers it, so this sweeps them all rather than the one
    # file the retirement edited.
    #
    # docs/how-it-works.md is deliberately NOT swept: it is the file whose job
    # is to explain what changed and why, and banning the phrase there would
    # make documenting the retirement a test failure.
    shipped = [*(ROOT / "plugins").rglob("SKILL.md"), *(ROOT / "plugins").rglob("agents/*.yaml")]
    assert len(shipped) > 5, "no shipped contracts found"
    for path in shipped:
        text = _flat(path.read_text(encoding="utf-8"))
        assert "degraded sequential mode" not in text, path.name
        assert "except under whole-workflow" not in text, path.name

    # Paired with the positive for the state that replaced it: a negative alone
    # goes stale in silence if the mode is reworded rather than removed.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    for name in ("implementation-skill", "report-result"):
        document = _flat((skill_root / name / "SKILL.md").read_text(encoding="utf-8"))
        assert "single-judge mode" in document, name


def test_the_contract_never_promises_a_document_for_rejected_input():
    # exit 2 comes from argparse and prints nothing on stdout. Listing it under
    # a sentence that promised an `error` document told coordinators to parse a
    # document that is never there -- the same "empty stdout reads as no plan"
    # hazard the rest of this contract exists to close.
    skill_root = ROOT / "plugins" / "dev-workflows" / "skills"
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )
    doc = _flat((ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8"))

    assert "Stdout is empty and the cause is on stderr" in implementation

    # Derive the document-emitting exits from the kind table rather than
    # listing them, so adding a kind cannot leave this sentence stale.
    sentence = re.search(
        r"Exits ([^.]*?) emit an `error` document carrying a `kind` on stdout; "
        r"exit `2` does not\.",
        implementation,
    )
    assert sentence, "the contract no longer says which exits carry a document"
    for code in sorted(cli.EXIT_BY_KIND.values()):
        assert f"`{code}`" in sentence.group(1), code

    assert "Exit `2` prints no document at all" in doc
    # The durable-trace claim must not cover the exit that cannot reach the log.
    trace = re.search(r"A run that failed at exit ([^.]*?) appends an", doc)
    assert trace, "the docs no longer scope the durable-trace claim"
    for code in sorted(cli.EXIT_BY_KIND.values()):
        assert f"`{code}`" in trace.group(1), code


def test_provider_versions_follow_release_policy():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected_version = project["project"]["version"]
    assert expected_version == "2.2.1"

    provider_plugin_manifests = [
        ROOT / "plugins" / "dev-workflows" / f".{host}-plugin" / "plugin.json"
        for host in ("antigravity", "claude", "codex", "cursor", "gemini")
    ]
    coupled_marketplace_manifests = [
        ROOT / f".{host}-plugin" / "marketplace.json"
        for host in ("antigravity", "gemini")
    ]

    assert all(
        _json(path)["version"] == expected_version
        for path in provider_plugin_manifests
    )
    assert all(
        _json(path)["plugins"][0]["version"] == expected_version
        for path in coupled_marketplace_manifests
    )

    claude_entry = _json(ROOT / ".claude-plugin" / "marketplace.json")["plugins"][0]
    assert "version" not in claude_entry

    cursor_marketplace = _json(ROOT / ".cursor-plugin" / "marketplace.json")
    assert "version" not in cursor_marketplace["plugins"][0]
    assert "version" not in cursor_marketplace.get("metadata", {})


def test_claude_marketplace_points_to_shared_lifecycle_skill_layout():
    marketplace = _json(ROOT / ".claude-plugin" / "marketplace.json")
    entry = marketplace["plugins"][0]
    plugin_root = (ROOT / entry["source"]).resolve()

    assert entry["source"] == "./plugins/dev-workflows"
    assert plugin_root.is_relative_to(ROOT.resolve())
    assert "strict" not in entry
    assert "version" not in entry
    assert {"review", "wirelog", "atomic-commit"} <= set(entry["tags"])

    manifest = _json(plugin_root / ".claude-plugin" / "plugin.json")
    implementation_path = plugin_root / "skills" / "implementation-skill" / "SKILL.md"
    commit_path = plugin_root / "skills" / "commit-atomic-change" / "SKILL.md"

    assert manifest["name"] == entry["name"] == "dev-workflows"
    for description in (manifest["description"], entry["description"]):
        assert "mandatory review" in description
        assert "Architect/Critic approval" in description
        assert "verified atomic commits" in description
    assert implementation_path.is_file()
    assert commit_path.is_file()

    implementation = _flat(implementation_path.read_text(encoding="utf-8"))
    commit = _flat(commit_path.read_text(encoding="utf-8"))
    assert "including documentation-only and trivial changes" in implementation
    assert "commit-atomic-change" in implementation
    assert "Reviewer, Architect, and Critic approve" in implementation
    assert "approved_candidate_tree" in commit


def test_cursor_marketplace_resolves_to_shared_lifecycle_skill_layout():
    marketplace = _json(ROOT / ".cursor-plugin" / "marketplace.json")
    entry = marketplace["plugins"][0]
    plugin_root = (ROOT / marketplace["metadata"]["pluginRoot"] / entry["source"]).resolve()

    assert marketplace["name"] == "agent-workflows"
    assert marketplace["owner"]["name"]
    assert plugin_root == (ROOT / "plugins" / "dev-workflows").resolve()

    manifest = _json(plugin_root / ".cursor-plugin" / "plugin.json")
    assert manifest["name"] == entry["name"] == "dev-workflows"
    for description in (manifest["description"], entry["description"]):
        assert "mandatory review" in description
        assert "Architect/Critic approval" in description
        assert "verified atomic commits" in description

    # A manifest `skills` path replaces Cursor's default folder discovery, so it
    # must point at the shared tree rather than a Cursor-only copy.
    skill_root = (plugin_root / manifest["skills"]).resolve()
    assert skill_root == (plugin_root / "skills").resolve()
    assert EXPECTED_ATOMIC_SKILLS | {"implementation-skill"} <= {
        path.parent.name for path in skill_root.glob("*/SKILL.md")
    }


def test_antigravity_plugin_root_exposes_shared_lifecycle_skills():
    plugin_root = ROOT / "plugins" / "dev-workflows"
    manifest = _json(plugin_root / "plugin.json")

    assert set(manifest) == {"$schema", "name", "description"}
    assert manifest["$schema"] == "https://antigravity.google/schemas/v1/plugin.json"
    assert manifest["name"] == "dev-workflows"
    assert "mandatory review" in manifest["description"]
    assert "Architect/Critic approval" in manifest["description"]
    assert "verified atomic commits" in manifest["description"]

    skill_root = plugin_root / "skills"
    implementation = _flat(
        (skill_root / "implementation-skill" / "SKILL.md").read_text(encoding="utf-8")
    )
    commit = _flat(
        (skill_root / "commit-atomic-change" / "SKILL.md").read_text(encoding="utf-8")
    )
    prompt = (
        skill_root / "implementation-skill" / "agents" / "antigravity.yaml"
    ).read_text(encoding="utf-8")

    assert "including documentation-only and trivial changes" in implementation
    assert "Reviewer, Architect, and Critic approve" in implementation
    assert "approved_candidate_tree" in commit
    assert "/dev-workflows:implementation-skill" in prompt
    assert "independent review" in prompt
    assert "Architect/Critic approval" in prompt
    assert "verified atomic commit" in prompt


def test_package_metadata_uses_wirelog_terminology():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    module_docstring = (
        ROOT / "src" / "agent_workflows_harness" / "__init__.py"
    ).read_text(encoding="utf-8")

    assert "Wirelog-based" in project["project"]["description"]
    assert "Wirelog-based" in module_docstring
    assert "Datalog" not in project["project"]["description"]
    assert "Datalog" not in module_docstring


def test_source_distribution_manifest_includes_plugin_assets():
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")

    assert "recursive-include plugins" in manifest
    assert "recursive-include docs" in manifest
    assert "include .agents/plugins/marketplace.json" in manifest
    assert "include .antigravity-plugin/marketplace.json" in manifest
    assert "include .claude-plugin/marketplace.json" in manifest
    assert "include .cursor-plugin/marketplace.json" in manifest
    assert "include .gemini-plugin/marketplace.json" in manifest


def test_built_artifacts_match_runtime_and_plugin_distribution_contract(tmp_path):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--no-isolation",
            "--outdir",
            str(tmp_path),
            str(ROOT),
        ],
        check=True,
        text=True,
        capture_output=True,
    )

    sdist = next(tmp_path.glob("agent_workflows-*.tar.gz"))
    wheel = next(tmp_path.glob("agent_workflows-*.whl"))

    with tarfile.open(sdist, "r:gz") as archive:
        sdist_members = set(archive.getnames())
    required_suffixes = {
        ".agents/plugins/marketplace.json",
        ".antigravity-plugin/marketplace.json",
        ".claude-plugin/marketplace.json",
        ".cursor-plugin/marketplace.json",
        ".gemini-plugin/marketplace.json",
        "plugins/dev-workflows/plugin.json",
        "plugins/dev-workflows/.cursor-plugin/plugin.json",
        "plugins/dev-workflows/skills/report-result/SKILL.md",
        "plugins/dev-workflows/skills/commit-atomic-change/SKILL.md",
        "plugins/dev-workflows/skills/validate-security/SKILL.md",
        "plugins/dev-workflows/skills/validate-data-change/SKILL.md",
        "plugins/dev-workflows/skills/validate-deployment/SKILL.md",
        "src/agent_workflows_harness/ontology_packs/security.json",
        "src/agent_workflows_harness/ontology_packs/data-change.json",
        "src/agent_workflows_harness/ontology_packs/deployment.json",
    }
    assert all(
        any(member.endswith(suffix) for member in sdist_members)
        for suffix in required_suffixes
    )

    with zipfile.ZipFile(wheel) as archive:
        wheel_members = set(archive.namelist())
    assert "agent_workflows_harness/cli.py" in wheel_members
    assert "agent_workflows_harness/selector.py" in wheel_members
    assert any(name.endswith(".dist-info/entry_points.txt") for name in wheel_members)
    assert not any(name.startswith("plugins/") for name in wheel_members)
    assert {
        "agent_workflows_harness/ontology_packs/security.json",
        "agent_workflows_harness/ontology_packs/data-change.json",
        "agent_workflows_harness/ontology_packs/deployment.json",
    } <= wheel_members

    # Install the built wheel away from the checkout and explicitly assert the
    # imported origin; an editable source import would hide missing resources.
    installed = tmp_path / "installed"
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-compile",
                    "--target", str(installed), str(wheel)], check=True, capture_output=True)
    script = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import agent_workflows_harness
assert Path(agent_workflows_harness.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
from agent_workflows_harness.cli import main
raise SystemExit(main(['--ontology-pack', 'security', '--ontology-pack', 'data-change',
    '--ontology-pack', 'deployment', '--touches', 'secret_handling',
    '--touches', 'schema_migration', '--touches', 'deployment_manifest']))
"""
    ran = subprocess.run([sys.executable, "-I", "-c", script, str(installed)],
                         cwd=tmp_path, check=True, text=True, capture_output=True)
    installed_plan = json.loads(ran.stdout)
    assert {row["skill_id"] for row in installed_plan["selected"]} >= {
        "validate-security", "validate-data-change", "validate-deployment"}
    assert {p["id"] for p in installed_plan["ontology_composition"]["packs"]} == {
        "security", "data-change", "deployment"}



def test_every_flag_the_documents_name_is_a_flag_the_cli_accepts():
    # Derived from the parser rather than repeating a literal. Asserting
    # `cli.main(["--print-ontology"]) == 0` would only catch renaming the flag
    # and forgetting the test -- the likelier miss is renaming the flag,
    # updating the test, and leaving every document naming a flag that no
    # longer parses. This catches that direction.
    known = set()
    for action in cli._parser()._actions:
        known.update(action.option_strings)
    assert {"--property", "--touches", "--ontology"} <= known, "parser introspection broke"

    sources = [
        ROOT / "README.md",
        ROOT / "README.ko.md",
        ROOT / "docs" / "how-it-works.md",
        ROOT / "plugins" / "dev-workflows" / "skills" / "implementation-skill" / "SKILL.md",
    ]
    seen = set()
    from_fences: set[str] = set()
    for path in sources:
        text = path.read_text(encoding="utf-8")
        # Inline-backticked flags and flags inside fenced examples both count.
        # The runnable command a reader copies lives in a fence, so scanning
        # only inline text would let a typo there ship green.
        # Anchor on line starts and accept any language tag. An unanchored
        # pattern begins matching at a *closing* fence, and a restricted
        # alternation skips ```json openers and re-breaks the pairing the same
        # way -- either form silently captured prose and found no flags at all
        # in the one file this exists to read.
        flags = re.findall(r"`(--[a-z][a-z-]*)`", text)
        fenced = re.findall(r"(?<![`\w-])(--[a-z][a-z-]*)", "\n".join(
            # `[ \t]*` so a fence nested in a list is read too: today every
            # fence sits at column 0, so an indented one would be unread and
            # a typo inside it would ship green.
            re.findall(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", text, re.DOTALL | re.MULTILINE)
        ))
        from_fences.update(fenced)
        flags += fenced
        for flag in flags:
            seen.add(flag)
            assert flag in known, f"{path.name} names {flag}, which the CLI does not accept"
    assert "--print-ontology" in seen, "no document tells a caller the vocabulary is printable"
    # Guard the derived set. `seen` is satisfied by inline mentions alone, so a
    # fence scan that captured nothing -- which is how this half shipped broken
    # twice -- would leave the whole loop green.
    assert "--print-ontology" in from_fences, "the fenced examples contributed no flags"


def test_the_contract_routes_a_rejected_fact_at_the_printable_vocabulary():
    # Issue #11's failure is a coordinator that guesses a surface, gets exit 2,
    # and retreats to --property -- the keyword path the ontology replaces.
    # Making the contract merely truthful about exit 0 does not stop that; it
    # has to point somewhere.
    skill = _flat(
        (
            ROOT / "plugins" / "dev-workflows" / "skills" / "implementation-skill" / "SKILL.md"
        ).read_text(encoding="utf-8")
    )

    assert "`--print-ontology` prints exactly which ones" in skill
    assert "which is the keyword path the ontology exists to replace" in skill
    # Exit 0 no longer implies a plan, and the contract that tells coordinators
    # to branch on the exit code has to say so.
    assert "Exit `0` therefore means the command answered the question it" in skill
    assert "its document carries no `selected` key" in skill


def test_domain_skills_require_evidence_and_block_unavailable_checks():
    skills = ROOT / "plugins/dev-workflows/skills"
    expected = {"validate-security": "security_validation",
                "validate-data-change": "data_change_validation",
                "validate-deployment": "deployment_validation"}
    for skill_id, artifact in expected.items():
        assert SKILL_BY_ID[skill_id].output == artifact
        contract = _flat((skills / skill_id / "SKILL.md").read_text())
        assert f"Return `{artifact}`" in contract
        assert "approved_candidate_tree" in contract
        assert "required validation cannot run" in contract
        assert "return `blocked`" in contract
        assert "Selection does not authorize deployment" in contract
        for integration in ("implementation-skill", "report-result", "commit-atomic-change"):
            assert artifact in (skills / integration / "SKILL.md").read_text()


def test_documented_pack_commands_and_repository_example_execute(tmp_path, capsys):
    doc = (ROOT / "docs/how-it-works.md").read_text()
    examples = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", doc, re.DOTALL)
                if '"schema_version"' in block]
    assert len(examples) == 1
    repository_pack = tmp_path / "repo-pack.json"
    repository_pack.write_text(json.dumps(examples[0]))
    import shlex
    executed = []
    for block in re.findall(r"^```bash\n(.*?)^```", doc, re.DOTALL | re.MULTILINE):
        for line in block.splitlines():
            if not line.startswith("agent-workflows-harness ") or "--ontology-pack" not in line:
                continue
            argv = shlex.split(line)[1:]
            argv = [str(repository_pack) if arg == "./repo-pack.json" else arg for arg in argv]
            if "base.json" in argv:
                base = tmp_path / "base.json"
                base.write_text(json.dumps({"sub_class_of": [["Local", "Surface"]]}))
                argv = [str(base) if arg == "base.json" else arg for arg in argv]
            assert cli.main(argv) == 0
            result = json.loads(capsys.readouterr().out)
            if "--print-ontology" not in argv:
                assert any(s["skill_id"].startswith("validate-") and s["order"] < 80
                           for s in result["selected"])
            executed.append(argv)
    assert len(executed) == 5
