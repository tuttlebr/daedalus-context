---
name: operate-daedalus-context
description: Review, diagnose, and remediate the Daedalus context codebase and operate its Kubernetes stack. Use for repository or component code and documentation reviews, bug fixes, releases, recovery, refresh, and Daedalus integration.
---

# Operate Daedalus Context

Cover root orchestration, component implementation, configuration, and tests
within the requested scope. Use the repository's root contracts and Make
targets. Kubernetes is the only runtime deployment path;
`docker-compose.yaml` defines images for validation, building, and publishing.

## Ground the Task

1. Read the relevant sections of [README.md](../../../README.md), the
   [deployment guide](../../../docs/deployment.md), or
   [operations guide](../../../docs/operations.md), and run
   `make help` from the repository root. Check the current
   [Makefile](../../../Makefile) for command arguments and side effects.
2. Inspect `git status --short`. Preserve unrelated and component-local work.
3. Before changing deployment behavior, inspect
   [topology](../../../stack/topology.yaml), the selected file in
   [environments](../../../stack/environments/), and the
   [component lock](../../../stack/components.lock.yaml). Read applicable
   component `AGENTS.md` files before reviewing or editing their implementation.
4. Determine whether the user requested review/diagnosis only, source
   remediation, a live operation, data mutation, or registry publication,
   including authorization already given in this conversation. A request to
   review and fix authorizes in-scope source edits and local validation; it
   does not authorize deployment, registry writes, or production data changes.

Repository contracts and tested implementation determine current behavior. If
this skill disagrees, verify the discrepancy and correct the stale guidance
when source edits are authorized; report it during review-only work. Do not
adapt the runtime to an outdated instruction.

For documentation alignment, describe current behavior and reusable procedures.
Verify commands against their implementation, including submission versus
completion and cluster-resource versus data effects. Link canonical configuration
for versions and environment settings. Remove completed review reports, incident
snapshots, changelog prose, and migration narratives; keep history in Git. Check
callers before removing documents used as test fixtures, and preserve required
contract evidence and third-party license notices.

## Review Code and Remediate Bugs

For full code review, focused diff/component review, bug investigation, or
source remediation, read [Code review and remediation](references/code-review.md).
It maps owned code and tests, establishes evidence for findings, and guides
fixes through regression validation. A full review covers component internals
and their integration contracts, not just deployment health. Keep focused
requests focused; ordinary operations do not require a repository-wide audit.

Review-only requests produce prioritized, actionable findings without editing
repository files. When fixes are requested, carry confirmed in-scope defects
through implementation and validation, preserving unrelated changes. Report
remaining findings and validation limits explicitly.

## Select the Root Workflow

- Use `make validate-context` for this repository's contracts and owned charts
  without credentials or adjacent checkouts. `make validate-helm` also validates
  Hindsight when selected. See [Contributing](../../../CONTRIBUTING.md) for
  tool setup and the full source gate.
- Validate or publish local images with `make images-validate`,
  `make images-build`, `make images-release-refs`, or `make images-publish`.
- Prepare a cluster operation with `make doctor`, `make show-config`, and
  `make validate-cluster`.
- Use `make deploy` to validate, build/publish selected locally owned images
  from the checkout, reconcile exact unique versioned tags, and check health.
  Use `make update` to reconcile already-published references. Upstream images
  stay pinned; selected Hindsight delegates to its external owner. Use
  `make redeploy` only for an intentional restart.
- For [MCP LAN access](../../../docs/deployment.md#external-mcp-network-prerequisite)
  on installed servers, `make configure-mcp-ports` reuses the installed Kubernetes
  and UniFi Helm values. Their deployed image tags can differ from `.env`.
- Diagnose in layers with `make health-provider`,
  `make health-dependencies`, and `make health-integration`.
- Inspect restart blockers with `make recovery-status`; use `make restart`
  for an authorized restart with existing storage.
- Use `make health-stack` for combined JSON. When exact exit codes matter, run
  `make preflight` and then call `scripts/contextctl health-stack` directly.
- For refresh failures, stale collections, ingestion changes, or embedding
  contract changes, read [Refresh operations](references/refresh-operations.md).
  `make refresh-status` reads durable status; `make refresh-run` writes data;
  `make refresh-verify` creates a Kubernetes Job that reads retrieval data.
  Submission returns before Job completion; inspect completion and reports
  separately. `COLLECTIONS` is required to select refresh work. `seed-data`
  publishes PDFs and submits refresh Jobs; `stage-data` publishes PDFs only.
- Run `make publish-corpus`, `make stage-data`, `make seed-data`, or
  `make run-ingest` only when the user requested the corresponding data write.
- Generate Daedalus consumer settings with `make render-agent-env`. Keep
  secrets in the approved secret-management path.
- For local document extraction changes or NV-Ingest upgrades, follow the
  [parser contract and compatibility checks](../../../nv-ingest/local-parser/README.md).
  Run the parser image tests and engine tests in the pinned NV-Ingest runtime;
  verify extracted content through the actual consumer path, beyond readiness.

Use `COMPONENTS` to limit scope. Include selected dependencies or prove that
existing dependencies are healthy before operating on a dependent alone. Pass
ad hoc selections as Make command-line assignments so loading `.env` cannot
replace them. Local context checks still cover all owned charts; cluster renders,
default Secret existence checks, and capacity checks honor the selection.

## Enforce Safety Boundaries

- Before cluster operations, source the root `.env` with export enabled. Never
  print or commit its secret values. Local code review does not require loading
  production credentials.
- Require an approved literal `EXPECTED_CONTEXT` for every Kubernetes command.
  Do not derive it from the active context in the same operation.
- Preserve working LAN endpoints and consumer connections. Before changing
  exposure, inventory the actual clients, ports, routes, and allowlists; retain
  rollback configuration. Obtain approval for a compatibility break. Verify
  affected API paths from an ordinary non-node LAN client, or report an explicit
  user-approved skip. Cluster-only probes do not establish LAN compatibility.
- Each service owns its code and `chart/` in one root folder. Use the root
  Makefile for deployment; component `make render` and `make validate-chart`
  inspect the same chart locally through `scripts/service-chart.mk`. Do not
  introduce parallel installers or standalone copies of chart resources.
- [Hue MCP](../../../hue-mcp/README.md) is a Service and ingress policy for
  a separately managed server. Preserve its internal release and check the
  client Host header when verifying LAN access.
- The reference values are specific to Daedalus hardware and networking.
  `ENVIRONMENT=development` changes acceptance policy, not placement or storage.
  Use the documented per-component `*_VALUES_FILE` inputs for another site;
  explicit root `--set` values retain precedence. Preserve existing defaults.
- Treat `make deploy` as both registry and cluster writes. Its source workflow
  gates context, charts and selected Secrets before building/publishing, and
  publishes every selected owned image before reconciling any release. Preserve
  runtime image overrides, component/schedule selection and all durable data.
  Standalone `images-*` commands remain available for publication without rollout.
- Never delete PVCs, reset etcd, drop collections, or rerun ingestion merely to
  test persistence or health.
- Treat a provider process check, dependency check, and Daedalus integration
  check as different evidence. Do not claim end-to-end health from one layer.
- For review or diagnosis requests, remain read-only unless remediation is
  already authorized. A read-only data probe may still create a cluster resource;
  classify both effects before running it.

## Validate and Hand Off

For executable source changes, run the relevant component tests and
`make validate-local`. For cluster-facing changes, also run
`make validate-cluster` with the approved context when cluster access is in
scope; otherwise report that gate as pending and complete local validation.
For documentation or skill edits alone, run
`python3 .github/scripts/check_docs.py`, check command references and skill
metadata; building images or accessing the cluster is unnecessary. Cluster
client dry-runs do not reproduce every deploy override or establish runtime
acceptance; report separately any pending GPU, data, and consumer checks.

When a live operation is authorized, verify:

1. the orchestrator or Kubernetes control-plane result;
2. workload readiness and dependency health; and
3. a meaningful provider, ingestion, retrieval, or Daedalus data-plane path.

Report commands, selected components, side effects, and any deliberately
skipped live validation. Distinguish recovered service, remaining source
failures, and background work still awaiting acceptance.

## Keep the Skill Current

Before handing off a task that changes root workflows, contracts, review or
validation practices, or recovery behavior, review the relevant diff and
verified findings for a skill update.
Also review after a reusable user correction, a demonstrated recovery gap, or
a stale command or link. This is part of completing the task when the skill is
writable, not a separate deployment or scheduled background process.

- Make the smallest supported correction. Update workflow selection and safety
  invariants here; keep conditional operational detail in linked references.
- Keep versions, endpoints, schedules, timeout values, and model settings in
  their canonical repository files. Link to those files instead of copying
  values into the skill. Use code, tests, or verified runtime evidence to support
  each behavioral rule; temporary pod names, incident counts, and local
  workarounds belong in the task report.
- Reconcile guidance in the same change as the behavior when practical. Remove
  superseded advice instead of appending competing rules. Update root
  `AGENTS.md` only if skill discovery or task routing changes.
- Validate frontmatter with `skill-creator`'s `scripts/quick_validate.py` when
  available. Check changed Markdown links and command references against the
  repository, `make help`, and implementation without executing mutations. Use a
  configured pre-commit link hook when present; otherwise a temporary local
  hook can check relative paths and anchors without adding a repository-wide
  dependency. Preserve the existing automatic invocation policy.
- If no durable lesson or drift is found, leave the skill unchanged. Report an
  update briefly when made; flag an unresolved discrepancy rather than inventing
  guidance. Skill maintenance does not authorize extra runtime actions or
  require re-approval for work already authorized.
