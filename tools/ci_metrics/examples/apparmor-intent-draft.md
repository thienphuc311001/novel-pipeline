# Intent Draft — Reliable CI sandbox preflight

**Project:** novel-pipeline-v2
**Status:** Draft — retrospective teaching example, not approved
**Incident:** already resolved by commit `36a1dd71685f19d70bb9a7f81b32d5c271f45333`
**Authority:** No new bugfix, Issue, PR, Eval or deployment is authorized by this document.
**AI role:** Simulated Claude diagnosis authored in this Codex session. No Claude model/API was invoked.

## Problem

Run [38390136841, attempt 2](https://github.com/thienphuc311001/novel-pipeline/actions/runs/38390136841) failed before its Python sandbox probe completed. Its job lasted 25 seconds. The safe report records stage SANDBOX, SANDBOX_LAUNCH_FAILED, operation loopback, child exit 1, runner exit 2, no timeout and no model invocation.

The visible CI message “report missing or contract invalid” did not explain the launch problem. A report existed with ERROR; it was not an application assertion failure. Thirteen CI contract tests and the pinned-baseline check had passed.

## Signal and provenance

The detector's 3σ signal comes from a **mixed retrospective fixture**: 30 synthetic baseline durations, mean 54s, sample sigma 4.31517s, plus real incident/fix job durations 25s/54s. It scores the failure at -6.72048 effective sigmas and the fix at zero.

The 54s centre was deliberately selected from the later successful run. This is look-ahead for a classroom illustration, not proof that live monitoring would have detected the incident. The actual repository has too few comparable runs for production control limits.

## Diagnosis and confidence

**Verified:** the Bubblewrap launch failed during loopback setup, before model/grader execution. Host-side Python dependency imports and contract tests succeeded. CLI/sandbox readiness remained unverified.

**Strong inference:** required AppArmor setup was not guaranteed by the old workflow. It installed bubblewrap/apparmor but not apparmor-profiles and loaded a profile only if a checked /etc path existed. A subsequent workflow-only change explicitly installed and loaded the distro profile; the next run passed.

**Unverified:** the exact kernel/AppArmor denial path. Raw stderr/kernel audit logs are not available in the safe artifact. Do not turn an inferred permission cause into a fabricated log quote or claim a package was proven missing inside the failed sandbox.

## Impact

The required validation check could not establish filesystem/network boundaries, blocking CI readiness. Generic downstream reporting increased diagnosis effort. There is no evidence here of lost novel data, application regression or poor Coding Agent performance.

## Desired outcome

CI either demonstrates its required sandbox boundaries or returns a clear, sanitized setup error with the failing stage/operation. Supported host and sandbox dependency checks execute before readiness is accepted. Security protections remain active.

## Scope and constraints

For this hypothetical Intent, scope would be CI system dependency/profile setup and its preflight evidence. No application/test expectation changes, disabled security controls, personal credentials, paid models, Agent Eval continuation, merge or deployment.

The real incident is already fixed. Keep this example under tools/ci_metrics/examples; do not copy it into the active Intent backlog, approve it or reopen the old bug.

## Candidate response — technical proposal for review

Ensure the distro's apparmor-profiles package and its Bubblewrap profile are present; explicitly install/load the profile using the known package location, preserving AppArmor restrictions. Retain independent filesystem/network negative controls and safe stage/error diagnostics.

The detector does not choose this remedy. It follows from the read-only log/report/workflow comparison.

## Acceptance criteria

- A missing required preflight prerequisite produces a setup ERROR, never PASS.
- Sandbox launch and all required isolation controls succeed with the reviewed setup.
- Safe failure evidence identifies stage, child/runner exit and known operation without raw credentials.
- No model is called merely to prove environment readiness.
- A new incident requires a current unresolved problem and explicit human approval before Spec/Plan/implementation.

## Retrospective comparison with the actual fix

| Proposed response | Actual commit 36a1dd7 | Assessment |
| --- | --- | --- |
| Install the required profile package | Added apparmor-profiles | Match |
| Load the intended distro profile explicitly | Installed /usr/share/apparmor/extra-profiles/bwrap-userns-restrict under /etc/apparmor.d and loaded it | Match |
| Preserve security controls | No global security disable in the diff | Match |
| Verify readiness before acceptance | [Run 38393094970](https://github.com/thienphuc311001/novel-pipeline/actions/runs/38393094970): exit 0, DRY_RUN_COMPLETE, boundary probes true, model not invoked | Match |
| Improve the generic publisher message | Fix commit changed only setup; existing safe report supplies stage/operation | Not a new change in that commit; a possible separate future proposal, not implemented here |

The historical comparison supports the setup diagnosis. It does not prove live detector sensitivity or new Agent-profile loading.

## Open questions and workflow integration

Owner/Technical Lead would first confirm a new problem is still unresolved. For an actual new Intent: human approves Intent → Spec Draft → human approves Spec → Plan Draft → human approves Plan → scoped implementation/tests/PR review → final human merge decision. Follow root CLAUDE.md; a detector band or a Markdown status never grants approval.
