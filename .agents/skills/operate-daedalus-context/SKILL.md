---
name: operate-daedalus-context
description: Review or fix Daedalus Context, operate its Kubernetes stack, recover services and refresh retrieval data.
---

# Operate Daedalus Context

Check status, component instructions, [Makefile](../../../Makefile) and
`make help` at the root. Preserve local changes. Review and diagnosis are
read-only. For source review or repairs follow [code review](references/code-review.md).
Check component internals and integration for full audits. Keep live,
publication and data writes within their respective authorizations.

## Choose the operation

Check [deployment](../../../docs/deployment.md), [topology](../../../stack/topology.yaml),
[environment](../../../stack/environments/) and [lock](../../../stack/components.lock.yaml).
Pass `COMPONENTS` as a Make assignment. Include dependencies or establish
their health. Preserve site defaults, image overrides, schedules and storage.
Use component `*_VALUES_FILE` inputs. Root `--set` wins. Development changes
acceptance policy only. Use service-owned charts and root Make targets.

- `make validate-context` checks all owned charts locally. `validate-helm`
  includes selected Hindsight. Compose defines images only. Use
  `images-validate`, `images-build`, `images-release-refs` or `images-publish`.
- Before cluster work, export the root `.env` privately and require an approved
  literal `EXPECTED_CONTEXT` independent of active context. Run `make doctor`,
  `make show-config` and `make validate-cluster` without exposing secrets.
- `make deploy` gates context, charts and selected Secrets, then builds and
  publishes all selected owned images before reconciling unique tags and
  checking health. Keep upstream pins. Hindsight delegates to its owner.
  `update` uses published images. Reserve `redeploy` for intentional restarts.
- See [operations](../../../docs/operations.md). Check `health-provider`,
  `health-dependencies` and `health-integration` separately. For combined JSON
  use `health-stack`. For exact exits run `make preflight` then
  `scripts/contextctl health-stack`. Inspect `recovery-status` before authorized
  `restart`. Never reset etcd, delete PVCs, drop collections or ingest to test health.
- For [refresh](references/refresh-operations.md) select `COLLECTIONS`.
  `refresh-status` reads durable state. `refresh-run` writes data.
  `refresh-verify` creates a read-only retrieval Job. Check completion and
  reports separately. `stage-data` publishes PDFs. `seed-data` also submits
  refresh Jobs. Require requested writes for these, `publish-corpus` and
  `run-ingest`. Test [parser](../../../nv-ingest/local-parser/README.md)
  changes in the image, pinned engine and consuming application.
- `render-agent-env` generates consumer settings. Protect secrets.
  `configure-mcp-ports` reuses installed Kubernetes and UniFi Helm values,
  including image tags. Preserve [Hue](../../../hue-mcp/README.md)'s internal
  release and separate server. Check Host headers. Inventory LAN clients,
  ports, routes and allowlists before exposure changes. Back up configuration,
  preserve access, require approval for breaks and test actual APIs from a
  non-node LAN client or record an explicitly approved skip.

## Validate and Hand Off

Run component tests and `make validate-local` for code. Check cluster changes
with `make validate-cluster` when authorized. Verify live control-plane result,
readiness, dependencies and a consumer request separately. Report commands,
scope, effects, pending Jobs and untested GPU, data or client paths.

For docs or skill edits check metadata, local links, targets and
`python3 .github/scripts/check_docs.py` without cluster access. Reconcile
verified changes with existing procedures and conditional references.
Link canonical settings. Keep fixtures and licenses. Leave one-off evidence
in the report and update root routing only when discovery changes.
