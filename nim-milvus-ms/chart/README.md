# Daedalus Milvus Chart

The Daedalus chart applies [values.yaml](values.yaml) to the pinned Milvus
dependency in [Chart.yaml](Chart.yaml) and adds application disruption budgets. The root workflow supplies the storage classes
and always uses [post-render.py](post-render.py).

After the [root configuration setup](../../docs/deployment.md#configuration), run from
the repository root:

```bash
make deploy COMPONENTS=milvus
make health-provider COMPONENTS=milvus
make health-dependencies COMPONENTS=milvus
```

Required existing Secrets are `milvus-root-credentials` (`password`) and
`milvus-minio-credentials` (`accesskey`, `secretkey`). They remain externally
managed. Changing a Secret alone does not rotate a password already stored in
Milvus; coordinate the database credential and its consumers.

## Query capacity

The three query replicas each request 64 GiB and can use up to 96 GiB.
The scheduler prefers separate hosts. A host can match the affinity rule
even when other workloads have reserved most of its memory. In that case
the spread rule permits two replicas on one host and the third on another.
Losing the host with two replicas would leave only one available. Check
memory headroom during segment loading on any host that carries two.

Before an upgrade, compare allocatable memory with pod requests on each
eligible host. The root capacity check counts Ready nodes and cannot confirm
that the query replicas fit. The Deployment replaces one replica at a time
without requesting a fourth slot. Wait for all three replicas and verify a
search through the Agent before draining another host.

The post-renderer gives a retiring query pod ten minutes to transfer its
segments. The Deployment allows fifteen minutes for each rollout step.
The root Makefile allows 45 minutes for all three replacements. Override
`MILVUS_ROLLOUT_TIMEOUT` to adjust that window for Milvus alone. An
explicit `ROLLOUT_TIMEOUT` applies when the Milvus override is unset.

The grace period belongs to the outgoing pod. When upgrading from a shorter
grace period, drain each departing query node through the Milvus coordinator
and check that it holds no sealed segments or channels before replacement.
Keep serving a known retrieval query throughout the handoff. A Ready pod
can still be loading segments, and the collection can report Loaded while
a search still needs a departing node.

## Object storage

The bucket initialization hook reuses the pinned MinIO server image, which
includes the `mc` client; both image references are configured in
[values.yaml](values.yaml). The post-renderer updates the dependency's obsolete
`mc policy set` command to `mc anonymous set` and supplies taint-aware MinIO
topology spread. Use it for every render or reconciliation. Replica placement
and disruption budgets do not remove shared storage failure domains. Consult
the [recovery guide](../../docs/operations.md#recovery) before restarting stateful
workloads. Never reset metadata or delete claims as a health check.

Validate through root `make validate-helm`. The component tools under
[nim-milvus-ms](../README.md) are not the root deployment path.
