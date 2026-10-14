# Bài 13 — CI metrics feedback loop (local exercise)

**Status:** exercise implementation; operational thresholds/monitoring are not approved.
**Base:** main `0b5323797314009e3c8917ee6b8354aeabd707e0`, isolated branch `codex/lesson13-ci-metrics`.
**Scope:** new files under tools/ci_metrics only. No application/workflow/Eval/CLAUDE changes, API integration, scheduler, service, Issue, PR, push, merge or deployment.

A metric is a thermometer. The deterministic detector marks an unusual reading; a human/AI reader investigates evidence; an unresolved problem may become an Intent Draft. A reading alone grants no permission to fix code.

## 1. Real historical survey — 2026-10-14

Read GitHub's latest 100 requested runs: **10 distinct runs returned**. Job metadata was queried for the latest attempt of each run, including attempts 2 of 38390136841 and 38387190078. This is a snapshot of available history, not a permanent monitoring store or a claim to count every past attempt.

| Comparable series | Real samples | Observed duration | Baseline conclusion |
| --- | --- | --- | --- |
| Web / Core CI, Python Core + FastAPI 3.11, ubuntu-24.04, PR | 1 | 220s | Insufficient |
| Same workflow, Python 3.14 | 1 | 189s | Separate cohort, insufficient |
| Same workflow, React Node 22 | 1 | 14s | Separate cohort, insufficient |
| Historical Validate / Dry-run, successful PR jobs | 3 | 54s, 35s, 37s | Too few; workflow/environment evolved |
| Historical failing sandbox case / subsequent fix | 2 observations | 25s failure / 54s success | Case-study evidence, not a trained baseline |

Selected metric: **job duration seconds**, completed_at minus started_at. It captures slow jobs and unusually fast early failures. It excludes queue time. Do not use run updated_at minus created_at: that can include a rerun delay.

Do not pool job/runtime/workflow/event/runner variants. Do not average the ten run outcomes into a production failure rate: they mix a deliberate manual failure, retries, different jobs and setup changes. Skipped jobs even have zero/negative timestamp differences in this history; they are ineligible measurements.

The real input fixture contains one comparable successful 3.11 job and no future observation. Detector result: INSUFFICIENT_BASELINE, sample_count 1, action log, no sigma or AI/Intent proposal.

## 2. Deterministic detector and versioned policy

`detect.py` uses only Python standard library, reads JSON and prints JSON. It does not fetch GitHub, spawn processes, invoke AI, write state/Intent, run background work or approve a stage.

`policy.json` separates numbers from response choices. Draft defaults:

- At least 30 comparable successful completed baseline jobs; keep that reference frozen.
- Mean mu and **sample standard deviation s** from those baseline measurements.
- Effective scale = max(s, 1 second, 1% of abs(mu)), preventing division by zero or exaggerated ratios near zero.
- Score = (observed duration - mu) / effective scale.
- Two-sided bands; lower physical duration limit is clipped at zero.
- abs(score) >=1 → log; >=2 → read_only_diagnosis; >=3 → intent_draft_proposal. Highest crossed band wins; all are recommendations.
- Invalid/nonfinite/negative measured values and mixed/duplicate cohorts fail closed. Incomplete/skipped/missing observations are logged as DATA_UNAVAILABLE, not duration spikes.
- An explicit provenance label is required. GitHub rows require run_id/run_attempt/job_id; synthetic rows cannot be labelled real_github. Repeated actual jobs cannot be counted twice by changing their display IDs.
- No observation is included in its baseline. The same input and policy yield the same result; output includes the policy SHA-256.
- Safety flags prohibit automatic execution and require human approval. CLI cannot execute a configured action string.

For finite arithmetic, policy validation bounds sigma multipliers to <=100, relative floor to <=1, duration cap to <=7 days and floor to <=duration cap. The shipped cap is 86400s. These are exercise validation limits, not a production SLA.

Thirty samples is a **draft exercise minimum**, not proof of independence, stability or normality. These sample-SD bands are a simple exercise, not a certified Individuals/I-MR SPC implementation. [NIST notes that nominal false-alarm probabilities rely on assumptions about the process and known parameters](https://www.itl.nist.gov/div898/handbook/pmc/section3/pmc32.htm). When the floor is active, the scale is an operational safeguard, not the measured population sigma. The report always says production_monitoring_ready=false.

Pure point bands can miss a small persistent shift below their threshold. The drift test ramps until bands are crossed while the baseline remains frozen. EWMA/CUSUM, change-point calibration or failure-rate charts are later proposals, not implemented here.

## 3. Run locally — no API or dependency install

From this worktree root, Python 3.11+:

```sh
python -B -m unittest discover -s tools/ci_metrics/tests -p 'test_*.py' -v
python -B tools/ci_metrics/detect.py --dataset tools/ci_metrics/fixtures/github_history_2026-10-14.json
python -B tools/ci_metrics/detect.py --dataset tools/ci_metrics/fixtures/synthetic_durations.json
python -B tools/ci_metrics/detect.py --dataset tools/ci_metrics/fixtures/apparmor_retrospective.json
```

Optional --policy supplies a reviewed policy JSON. Default is the adjacent policy.json.

Exit codes: **0** analysis completed (even with an anomaly); **2** input/config error; **3** insufficient baseline or no observations. Cold start is never labelled healthy PASS. These exits do not change a GitHub job or deployment.

Fixtures:
- github_history_2026-10-14.json: real measured metadata only; insufficient baseline.
- synthetic_durations.json: arbitrary synthetic 220s reference, 30 values; normal → log → diagnosis → Draft proposal and a rising drift.
- apparmor_retrospective.json: **mixed retrospective**. Thirty synthetic reference values around 54s; two real job durations from the named runs. Its centre intentionally uses the later successful run. This is look-ahead for illustration, not out-of-sample validation or live anomaly evidence.

## 4. Closing the loop — retrospective simulation

| Step | Result and source |
| --- | --- |
| Deterministic alert | Synthetic reference mu54s, s4.31517s; real failed job25s → -6.72048 effective sigma → Draft proposal. Fixed job54s → zero → no alert. |
| Simulated Claude diagnosis | Codex authors a read-only Claude-role exercise, reading historical workflow/log/safe report/diff. **No Claude model/API is called.** |
| Observed failure | Run38390136841 attempt2: stageSANDBOX, SANDBOX_LAUNCH_FAILED, loopback, child1/runner2, no timeout/model. Generic publisher message reflects an ERROR report rather than a missing report. |
| Cause assessment | Sandbox launch failure is verified. AppArmor/profile setup is a strong inference supported by the workflow-only fix and next success; raw kernel audit/denial path remains unverified. |
| Intent | examples/apparmor-intent-draft.md: Draft, retrospective, not approved; evidence, impact, desired outcome, reviewed response and limits. |
| Compare actual fix | Commit36a1dd7 only changed agent-eval.yml: add apparmor-profiles, install/load its distro Bubblewrap profile. Run38393094970 passes dry-run/boundary probes, with model_invocation_attempted=false. |
| Stop | Incident is already resolved. No new active Intent backlog item, Issue, AppArmor patch, PR or Eval execution. |

Metric output is not proof of a cause. A healthy cache/optimization can also produce a fast-job alert; read-only diagnosis may dismiss it instead of opening a bug. Synthetic normal-noise tests demonstrate that even healthy data can cross 3sigma; no automatic fix is authorized.

## 5. Verification evidence

- Initial schema scaffold: 25 tests, 33 assertion failures, 0 setup/import errors, command exit1 — legitimate RED for missing detection/validation.
- Four added regression cases exposed missing aggregate urgency, duplicate actual-job identity, unbounded scale and boolean schema acceptance; RED4 → GREEN29.
- Synthetic-as-real provenance case: RED1 → GREEN31 after adding provenance validation.
- Cold-start review regression: five expected assertion failures for invalid eligible observations → GREEN32 after validation moved ahead of the insufficient-baseline return.
- Final detector suite: **32 tests PASS**, including real CLI process exits, hand-derived exact band boundaries, spike/fast failure, gradual drift, empty/missing data, zero variance/near-zero mean, ordinary variation, healthy speedup/normal-noise false alarms, configuration errors, de-duplication, unchanged inputs and repeatability.
- All three CLI fixture runs are verified separately with expected exits3/0/0. Retrospective output is not a production statistic.
- Final offline integration regression: Python 3.14.7, pre-existing disposable dependency environment and local FFmpeg; `python -B -m pytest -p no:cacheprovider -q -rA --junitxml=<temporary report>` → **392 passed, 5 xfailed, 184 subtests passed**, exit0 in 121.91s. One existing Starlette/httpx deprecation warning remains. Source was mounted read-only in a network-isolated Bubblewrap process with fresh temporary HOME/config. Reports: /tmp/lesson13-verify-final._ltkglzn/pytest.log and pytest.xml (temporary local artifacts).
- No application build/provider call or new GitHub Actions run was performed. The existing offline mocked Eval contract unit tests were collected by pytest; no Eval Runner/live agent/model was invoked. These results do not verify real TTS/YouTube or deployment readiness.
- Independent read-only review: no Critical/Major findings; its cold-start Minor is fixed and re-reviewed. This document does not approve operation of monitoring.

## 6. Approval integration and future operating conditions

For a genuinely new unresolved incident:

**metrics signal → read-only evidence diagnosis → Intent Draft → explicit human Intent approval → Spec Draft → explicit Spec approval → Plan Draft → explicit Plan approval → scoped implementation/tests/PR review → final human merge decision.**

Use root CLAUDE.md as authority, including immediate next-stage drafting after human approval. A sigma score, AI recommendation or Markdown status cannot approve a stage. No production deployment target is approved; CD remains a separate human decision.

Before actual automated monitoring:
1. Collect more comparable samples over representative time/load/cache conditions. Review independence, distribution, workflow/runtime changes and failed/skipped/retry handling; keep source/run/attempt/job provenance.
2. Approve a stable baseline and response policy; version both, define re-baselining rather than silently learning drift into normality.
3. Add a reviewed read-only GitHub collector with minimal actions:read permission, pagination, retention and persistent deduplication/resolved-incident state. No personal tokens in logs.
4. Calibrate false alarms, cooldown/persistence and missed incidents against labelled cases. A single point alarm is only a prompt to investigate.
5. Review separate AI authentication, log redaction, prompt-injection/tool/network boundaries and budgets before any model integration. Never execute PR code with triage credentials.
6. Select a GitHub-triggered/manual invocation and approved artifact/state storage; no local scheduler/server is supplied here. Current detector rereads the provided file only.
7. Preserve owner approval gates and suppression of already fixed incidents; never auto-merge/deploy or promote the old AppArmor exercise into new work.

All of the above are future proposals. No collector, scheduler, AI API workflow, permissions, secret, Issue or PR is configured by this exercise.
