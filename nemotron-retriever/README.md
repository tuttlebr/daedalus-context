# Nemotron Retriever

The chart deploys separate vLLM servers for embedding and reranking, with
adapters for daedalus-agent and NV-Ingest. Model identities, revisions,
dimensions and API contracts live in
[stack/rag-schema.yaml](../stack/rag-schema.yaml). Images, serving flags,
resources, replicas, and caches are configured in [values.yaml](chart/values.yaml).

Each role selects its runtime image with a role-specific `image` setting.
The top-level image is the fallback.
Keep chart settings, the retrieval schema, and the
[component lock](../stack/components.lock.yaml) aligned.

## Deployment

Run from the repository root after the
[configuration and context setup](../docs/deployment.md#configuration):

```bash
make deploy COMPONENTS=retriever
make health-provider COMPONENTS=retriever
make health-dependencies COMPONENTS=retriever
make health-integration COMPONENTS=retriever
```

The root workflow applies [values-daedalus.yaml](chart/values-daedalus.yaml) in the
shared `daedalus` namespace. This is a reference cluster profile with Cilium
networking and reviewed GPU/cache settings. Review it before using another
cluster; the development environment does not replace it with a generic GPU
setup. GPU placement, compatible kernels, available device
memory, model access, and cache storage must satisfy the selected serving
profile. Initial startup can require model downloads. Set
`huggingFace.existingSecret` when credentials are required; manage the token
outside Helm.

The reference profile pins both roles to `daedalus-02`, with one GPU per role.
The reranker requires the `nvidia.com/gpu.product: NVIDIA-L40S` label.
vLLM uses Marlin on this GPU for NVFP4 weights with BF16 activations. The
reference profile sets `--gpu-memory-utilization=0.65`. Check actual
free device memory before rollout; one allocatable GPU does not establish model
startup capacity. This profile does not target smaller A30 devices or GB10
shared host memory. Another GPU profile needs separate serving validation.
When overriding `extraArgs`, preserve the complete argument list: Helm replaces
lists instead of appending to them. The embedder has its own memory/placement
settings; changing the reranker does not require moving it.

The [reference values](chart/values-daedalus.yaml) set `VLLM_NO_USAGE_STATS=1`
and `HF_HUB_DISABLE_TELEMETRY=1` on both model servers. Preserve both entries
when overriding either `extraEnv` list. A change to these flags replaces the
affected pod. With one replica per role, roll one server at a time and check
the embedding and ranking APIs between changes. Model downloads still use
Hugging Face Hub when the pinned revision is absent from the cache.

## Request contracts

Default in-cluster endpoints:

| API | Endpoint | Response |
| --- | --- | --- |
| Embeddings | `http://nemotron-retriever-embedder.daedalus.svc.cluster.local:8000/v1/embeddings` | `data[].embedding` |
| Daedalus reranking | `http://nemotron-retriever-reranker.daedalus.svc.cluster.local:8000/rerank` | `results[].relevance_score` |
| NIM reranking | `http://nemotron-retriever-reranker.daedalus.svc.cluster.local:8000/v1/ranking` | `rankings[].logit` |

Keep the compatibility adapter enabled for these contracts. Its implementation
is [files/nim_compat.py](chart/files/nim_compat.py). `/adapter-health` checks the adapter
and upstream model service.

The embedder's `v2` backend translates both NIM `input`/`input_type` and native
role-aware `messages` into the same `/v2/embed` request contract. Use role
`query` for search queries and `document` for passages. The model's prompt
template supplies role prefixes; do not add them a second time. Responses are
finite, normalized vectors in the configured retrieval space.

For local request testing, establish the root context first and forward the
Service:

```bash
make preflight
kubectl --namespace "$DAEDALUS_NAMESPACE" port-forward \
  service/nemotron-retriever-embedder 8000:8000
```

In another terminal, the adapter selects its configured model when `model` is
omitted:

```bash
curl --fail-with-body http://127.0.0.1:8000/v1/embeddings \
  --header 'Content-Type: application/json' \
  --data '{"input":"How is AI used in robotics?","input_type":"query"}'

curl --fail-with-body http://127.0.0.1:8000/v1/embeddings \
  --header 'Content-Type: application/json' \
  --data '{"input":["Robots use AI to perceive and plan."],"input_type":"document"}'
```

[smoke-test.sh](smoke-test.sh) uses this localhost port-forward and lets the
adapter select its configured model. Set `EMBED_BASE_URL` and optionally
`EMBED_MODEL` to test another intended endpoint or served alias. The helper
requires Python 3 and curl and makes an embedding request without writing data.

For ranking, forward the reranker Service to local port 8001 using the same
context setup, then call the native API:

```bash
curl --fail-with-body http://127.0.0.1:8001/rerank \
  --header 'Content-Type: application/json' \
  --data '{"query":"How is AI used in robotics?","documents":["Robots use AI to perceive and plan.","Bananas contain potassium."],"top_n":2}'
```

NIM callers use `/v1/ranking` with `query: {text: ...}` and `passages: [{text:
...}]`. The classification backend scores structured query/document pairs,
sorts logits, preserves source indices, and applies `top_n` after scoring.
Any failed pair fails the request. Raw logits can be negative; higher means
more relevant. Do not apply a probability cutoff without calibration.

Clients request `Nemotron-3.5-Rerank-8B`. The chart loads the pinned
`nvidia/Nemotron-3.5-Rerank-8B-NVFP4` checkpoint. Previous request names
are listed under `reranker.servedModelAliases`. An alias
selects the configured checkpoint; it does not select another vector space.
Native `/classify` requests can be proxied for multimodal ranking, while the
`/rerank` and `/v1/ranking` translation paths accept text documents.

## Capacity and availability

The reference profile lets the adapter keep up to eight classification
requests in flight across all callers. vLLM still runs at most four sequences
at a time. This overlaps HTTP and template processing with GPU work. The
base chart uses four requests. When tuning `reranker.rankingConcurrency`,
measure short searches alongside longer batches and verify relevance order,
timeouts and queueing for both workloads.

Consult the role values for context lengths, resource requests, GPU requirements,
and cache sizes. Cache capacity must accommodate the pinned weights and any
retained revisions. Do not delete model PVCs or assume they can shrink during
rollback. Model revisions and the vendored reranker template are pinned; license
and attribution files are retained in [files/nemotron-rerank-notices/](chart/files/nemotron-rerank-notices).

The base configuration uses one replica per role. The embedder has an ephemeral
cache and rolling updates; the reranker has a persistent cache and `Recreate`.
Reranking is optional and consumers must fail open when it is unavailable.
Model warmup and eligible GPU capacity affect recovery time.

For more than one replica, the chart requires `RollingUpdate` and either
disabled persistence or `persistence.multiReplicaSafe=true` backed by verified
cross-node mount behavior. Multi-replica renders add disruption budgets and hard
hostname spread. Replica counts alone do not establish availability.

The servers execute model code under `--trust-remote-code`; keep revisions
reviewed and pinned. Restrict model APIs to intended workloads and LAN clients,
including the ability of multimodal requests to fetch caller-supplied URLs.

## LAN access

The base chart uses ClusterIP. The root
[production overlay](chart/values-daedalus.yaml) configures fixed NodePorts:

| Service | NodePort | API port |
| --- | --- | --- |
| `nemotron-retriever-embedder` | `30085` | `8000` |
| `nemotron-retriever-reranker` | `30086` | `8000` |

LAN clients can use any cluster node's LAN address with the fixed port, including
when a model moves to another node. Internal clients use the Service DNS names.
The reference overlay uses the addressless `daedalus.ai/nodeport-only`
LoadBalancer class. Cilium checks the original source against the Service's
LAN, VPN and cluster source ranges before forwarding. On a remote backend,
the packet can carry Cilium's `world` identity after source NAT. The forwarding
policy admits that identity on the selected model's API port.

The root deployment checks `bpf-lb-source-range-all-types` before installing
this policy and checks Deployment rollout and Cilium policy readiness for the
addressless class. To verify the client path, send an embedding and a rerank
request from a non-node LAN client through a node remote from each backend.

Preserve existing endpoint names, ports, routes, and ordinary LAN clients.
Before exposure changes,
retain rollback configuration and obtain approval for any compatibility break;
verify both API functionality and non-node LAN access afterward.

## Validation

From this directory:

```bash
make test
make validate
```

These checks exercise the adapter and render the chart locally. Root
`make validate-helm` checks integration contracts; executable changes also need
`make validate-local`. Cluster-facing acceptance uses the root guarded health
and validation targets. Helm test creates a cluster resource and is a separate
live operation.
