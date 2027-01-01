import pathlib
import hashlib
import shutil
import subprocess
import unittest

import yaml
from jinja2 import Environment


CHART_DIR = pathlib.Path(__file__).parents[1] / "chart"


def helm_template(*extra_args: str, namespace: str = "review-namespace"):
    command = [
        "helm",
        "template",
        "review",
        str(CHART_DIR),
        "--namespace",
        namespace,
        *extra_args,
    ]
    return subprocess.run(command, check=False, capture_output=True, text=True)


@unittest.skipUnless(shutil.which("helm"), "helm is required for chart render tests")
class ChartRenderTests(unittest.TestCase):
    def test_release_namespace_and_standard_labels_are_applied(self):
        result = helm_template()
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [resource for resource in yaml.safe_load_all(result.stdout) if resource]
        self.assertGreater(len(resources), 0)
        for resource in resources:
            metadata = resource.get("metadata", {})
            self.assertEqual(metadata.get("namespace"), "review-namespace")
            labels = metadata.get("labels", {})
            self.assertEqual(labels.get("app.kubernetes.io/name"), "nemotron-retriever")
            self.assertEqual(labels.get("app.kubernetes.io/instance"), "review")
            self.assertEqual(labels.get("app.kubernetes.io/version"), "0.34.0")
            self.assertIsNotNone(labels.get("app.kubernetes.io/component"))
            self.assertEqual(labels.get("app.kubernetes.io/part-of"), "daedalus-context")
            self.assertEqual(labels.get("daedalus.ai/tier"), "online")
            self.assertEqual(labels.get("daedalus.ai/capability"), "retrieval")

        services = [resource for resource in resources if resource["kind"] == "Service"]
        self.assertEqual(len(services), 2)
        self.assertTrue(all(service["spec"]["type"] == "ClusterIP" for service in services))
        self.assertTrue(
            all("externalTrafficPolicy" not in service["spec"] for service in services)
        )
        self.assertFalse(
            any(resource["kind"] == "CiliumNetworkPolicy" for resource in resources)
        )

        network_policies = [
            resource for resource in resources if resource["kind"] == "NetworkPolicy"
        ]
        self.assertEqual(len(network_policies), 2)
        for policy in network_policies:
            component = policy["metadata"]["labels"]["daedalus.ai/target-component"]
            self.assertIn(component, {"embedder", "reranker"})
            self.assertEqual(
                policy["spec"]["podSelector"]["matchLabels"][
                    "app.kubernetes.io/component"
                ],
                component,
            )
            sources = policy["spec"]["ingress"][0]["from"]
            self.assertEqual(
                {
                    source["namespaceSelector"]["matchLabels"][
                        "kubernetes.io/metadata.name"
                    ]
                    for source in sources
                },
                {"daedalus", "nv-ingest"},
            )
            self.assertEqual(policy["spec"]["ingress"][0]["ports"][0]["port"], 8080)

        deployments = [
            resource for resource in resources if resource["kind"] == "Deployment"
        ]
        for deployment in deployments:
            pod_labels = deployment["spec"]["template"]["metadata"]["labels"]
            self.assertEqual(pod_labels["app.kubernetes.io/part-of"], "daedalus-context")
            images = {
                container["name"]: container["image"]
                for container in deployment["spec"]["template"]["spec"]["containers"]
            }
            self.assertEqual(
                images[deployment["metadata"]["labels"]["app.kubernetes.io/component"]],
                "vllm/vllm-openai:v0.34.0",
            )
            self.assertEqual(images["nim-compat"], "python:3.12.11-alpine3.22")
            self.assertTrue(all("@sha256:" not in image for image in images.values()))

    def test_reranker_classification_runtime_and_checkpoint_template(self):
        result = helm_template()
        self.assertEqual(result.returncode, 0, result.stderr)
        resources = [r for r in yaml.safe_load_all(result.stdout) if r]
        deployment = next(r for r in resources if r["kind"] == "Deployment"
                          and r["metadata"]["labels"]["app.kubernetes.io/component"] == "reranker")
        containers = deployment["spec"]["template"]["spec"]["containers"]
        server = next(c for c in containers if c["name"] == "reranker")
        args = server["args"]
        self.assertEqual(args[0], "nvidia/Nemotron-3.5-Rerank-8B-NVFP4")
        self.assertEqual(args[args.index("--served-model-name") + 1], "Nemotron-3.5-Rerank-8B")
        self.assertIn("nvidia/Nemotron-3.5-Rerank-8B-BF16", args)
        self.assertIn("--revision=ee74b293ca1c525b9bb71cc6edda1bdccc6996b4", args)
        self.assertIn("nvidia/llama-nemotron-rerank-1b-v2", args)
        for flag in ('--runner=pooling', '--dtype=bfloat16', '--max-model-len=32768',
                     '--gpu-memory-utilization=0.65', '--max-num-seqs=4',
                     '--compilation-config={"compile_mm_encoder":true}',
                     '--limit-mm-per-prompt={"image":1}',
                     '--chat-template-content-format=openai',
                     '--pooler-config={"seq_pooling_type":"MEAN","use_activation":false}'):
            self.assertIn(flag, args)
        adapter = next(c for c in containers if c["name"] == "nim-compat")
        env = {item["name"]: item.get("value") for item in adapter["env"]}
        self.assertEqual(env["RERANKER_MODEL"], "Nemotron-3.5-Rerank-8B")
        self.assertEqual(env["RANKING_BACKEND"], "classify")
        self.assertEqual(env["RANKING_CONCURRENCY"], "4")
        cache = next(r for r in resources if r["kind"] == "PersistentVolumeClaim")
        self.assertEqual(cache["spec"]["resources"]["requests"]["storage"], "40Gi")

        source = (CHART_DIR / "files" / "nemotron-rerank.jinja").read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         "f2fb4bb2c72df2255ca5b7047d8dc38842302fed3860b67ec161144cb71e39e3")
        template = next(r["data"]["nemotron-rerank.jinja"] for r in resources
                        if r["kind"] == "ConfigMap" and "nemotron-rerank.jinja" in r["data"])
        render = Environment().from_string(template).render
        self.assertEqual(render(messages=[
            {"role": "query", "content": [{"type": "text", "text": "What is [IMG]?"}]},
            {"role": "document", "content": [{"type": "text", "text": "Literal <s>."}]},
        ]), "query: What is [\u200cIMG]?\n\npassage: Literal <\u200cs>.")
        self.assertEqual(render(messages=[
            {"role": "query", "content": [{"type": "text", "text": "Question"}]},
            {"role": "document", "content": [{"type": "image"}, {"type": "text", "text": "Text"}]},
        ]), "[IMG] query: Question\n\npassage: Text")

    def test_reference_model_servers_opt_out_of_usage_reporting(self):
        rendered = helm_template("--values", str(CHART_DIR / "values-daedalus.yaml"))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        deployments = {
            doc["metadata"]["labels"]["app.kubernetes.io/component"]:
                doc["spec"]["template"]["spec"]["containers"]
            for doc in yaml.safe_load_all(rendered.stdout) if doc and doc["kind"] == "Deployment"
        }
        self.assertEqual(set(deployments), {"embedder", "reranker"})
        for component, containers in deployments.items():
            with self.subTest(component=component):
                server = next(c for c in containers if c["name"] == component)
                for name in ("VLLM_NO_USAGE_STATS", "HF_HUB_DISABLE_TELEMETRY"):
                    values = [item.get("value") for item in server["env"] if item["name"] == name]
                    self.assertEqual(values, ["1"])

    def test_reference_reranker_placement_preserves_serving_and_storage_contracts(self):
        base = helm_template()
        reference = helm_template("--values", str(CHART_DIR / "values-daedalus.yaml"))
        self.assertEqual(base.returncode, 0, base.stderr)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        rendered = [list(filter(None, yaml.safe_load_all(result.stdout)))
                    for result in (base, reference)]
        deployments = [{r["metadata"]["labels"]["app.kubernetes.io/component"]:
                        r["spec"]["template"]["spec"] for r in resources
                        if r["kind"] == "Deployment"} for resources in rendered]
        self.assertEqual(deployments[1]["embedder"]["nodeSelector"], {
            "kubernetes.io/arch": "amd64", "kubernetes.io/hostname": "daedalus-02",
        })
        self.assertEqual(deployments[1]["reranker"]["nodeSelector"], {
            "kubernetes.io/arch": "amd64", "nvidia.com/gpu.product": "NVIDIA-L40S",
            "kubernetes.io/hostname": "daedalus-02",
        })
        adapter = next(c for c in deployments[1]["reranker"]["containers"] if c["name"] == "nim-compat")
        env = {item["name"]: item.get("value") for item in adapter["env"]}
        self.assertEqual(env["RANKING_CONCURRENCY"], "8")
        self.assertNotEqual(helm_template("--set", "reranker.rankingConcurrency=9").returncode, 0)
        for role in ("reranker", "embedder"):
            servers = [next(c for c in pods[role]["containers"] if c["name"] == role)
                       for pods in deployments]
            # A placement overlay must not replace the argument list or change
            # model identity, checkpoint, GPU allocation, or embedder settings.
            self.assertEqual(servers[0]["args"], servers[1]["args"])
            self.assertEqual(servers[0]["resources"], servers[1]["resources"])
            utilization = [arg for arg in servers[1]["args"]
                           if arg.startswith("--gpu-memory-utilization=")]
            self.assertEqual(utilization, ["--gpu-memory-utilization=" +
                                           ("0.65" if role == "reranker" else "0.45")])
        claims = [[r for r in resources if r["kind"] == "PersistentVolumeClaim"]
                  for resources in rendered]
        self.assertEqual(claims[0], claims[1])
        self.assertEqual(len(claims[1]), 1)
        cache = next(v for v in deployments[1]["reranker"]["volumes"]
                     if v["name"] == "model-cache")
        self.assertEqual(cache["persistentVolumeClaim"]["claimName"],
                         claims[1][0]["metadata"]["name"])

    def test_component_specific_ingress_cidrs_are_rendered(self):
        result = helm_template(
            "--set",
            "networkPolicy.ingressCIDRs.embedder[0]=192.168.1.0/24",
            "--set",
            "networkPolicy.ingressCIDRs.reranker[0]=10.20.0.0/16",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [resource for resource in yaml.safe_load_all(result.stdout) if resource]
        policies = {
            resource["metadata"]["labels"]["daedalus.ai/target-component"]: resource
            for resource in resources
            if resource["kind"] == "NetworkPolicy"
        }
        self.assertEqual(set(policies), {"embedder", "reranker"})

        for component, expected_cidr in {
            "embedder": "192.168.1.0/24",
            "reranker": "10.20.0.0/16",
        }.items():
            sources = policies[component]["spec"]["ingress"][0]["from"]
            self.assertEqual(
                [source["ipBlock"]["cidr"] for source in sources if "ipBlock" in source],
                [expected_cidr],
            )

    def test_any_node_exposure_uses_fixed_nodeports_and_scoped_forwarding(self):
        result = helm_template("--values", str(CHART_DIR / "values-daedalus.yaml"))
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [
            resource for resource in yaml.safe_load_all(result.stdout) if resource
        ]
        services = {
            resource["metadata"]["labels"]["app.kubernetes.io/component"]: resource
            for resource in resources
            if resource["kind"] == "Service"
        }
        self.assertEqual(set(services), {"embedder", "reranker"})

        for component, node_port in {"embedder": 30085, "reranker": 30086}.items():
            service = services[component]
            self.assertEqual(service["spec"]["type"], "LoadBalancer")
            self.assertEqual(service["spec"]["externalTrafficPolicy"], "Cluster")
            self.assertEqual(service["spec"]["ports"][0]["nodePort"], node_port)
            self.assertNotIn("clusterIP", service["spec"])
            self.assertEqual(
                service["spec"]["loadBalancerClass"], "daedalus.ai/nodeport-only"
            )
            self.assertTrue(service["spec"]["allocateLoadBalancerNodePorts"])
            self.assertEqual(
                service["spec"]["loadBalancerSourceRanges"],
                ["192.168.1.0/24", "172.30.50.0/24", "10.0.0.0/16"],
            )
            self.assertEqual(
                service["metadata"]["annotations"]["service.cilium.io/src-ranges-policy"],
                "allow",
            )

        policies = [r for r in resources if r["kind"] == "NetworkPolicy"]
        self.assertEqual(len(policies), 2)
        for policy in policies:
            self.assertIn(
                {"ipBlock": {"cidr": "192.168.1.0/24"}},
                policy["spec"]["ingress"][0]["from"],
            )
        forwarding = {
            r["metadata"]["labels"]["daedalus.ai/target-component"]: r
            for r in resources
            if r["kind"] == "CiliumNetworkPolicy"
        }
        self.assertEqual(set(forwarding), {"embedder", "reranker"})
        for component, policy in forwarding.items():
            self.assertEqual(
                policy["spec"]["endpointSelector"]["matchLabels"],
                services[component]["spec"]["selector"],
            )
            self.assertEqual(
                policy["spec"]["ingress"],
                [{
                    "fromEntities": ["host", "remote-node", "world"],
                    "toPorts": [{"ports": [{"port": "8080", "protocol": "TCP"}]}],
                }],
            )

    def test_node_forwarding_only_targets_exposed_services_and_their_api_port(self):
        result = helm_template(
            "--set", "networkPolicy.ciliumNodePort.enabled=true",
            "--set", "embedder.service.type=NodePort",
            "--set", "nimCompatibility.enabled=false",
            "--set", "embedder.port=8100",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        policies = [
            r for r in yaml.safe_load_all(result.stdout)
            if r and r["kind"] == "CiliumNetworkPolicy"
        ]
        self.assertEqual(len(policies), 1)
        self.assertEqual(
            policies[0]["spec"]["ingress"][0]["fromEntities"], ["host", "remote-node"]
        )
        self.assertEqual(
            policies[0]["spec"]["endpointSelector"]["matchLabels"][
                "app.kubernetes.io/component"
            ], "embedder",
        )
        self.assertEqual(
            policies[0]["spec"]["ingress"][0]["toPorts"][0]["ports"],
            [{"port": "8100", "protocol": "TCP"}],
        )

    def test_load_balancer_forwarding_still_requires_source_filtering(self):
        result = helm_template(
            "--set", "networkPolicy.ciliumNodePort.enabled=true",
            "--set", "embedder.service.type=LoadBalancer",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("loadBalancerSourceRanges must contain", result.stderr)

    def test_empty_ingress_sources_deny_all_ingress(self):
        result = helm_template("--set-json", "networkPolicy.ingressNamespaces=[]")
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [resource for resource in yaml.safe_load_all(result.stdout) if resource]
        policies = [
            resource for resource in resources if resource["kind"] == "NetworkPolicy"
        ]
        self.assertEqual(len(policies), 2)
        self.assertTrue(all(policy["spec"]["ingress"] == [] for policy in policies))

    def test_network_policy_targets_vllm_port_without_compatibility_adapter(self):
        result = helm_template(
            "--set",
            "nimCompatibility.enabled=false",
            "--set",
            "embedder.port=8100",
            "--set",
            "reranker.port=8200",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [resource for resource in yaml.safe_load_all(result.stdout) if resource]
        policy_ports = {
            resource["metadata"]["labels"]["daedalus.ai/target-component"]: resource[
                "spec"
            ]["ingress"][0]["ports"][0]["port"]
            for resource in resources
            if resource["kind"] == "NetworkPolicy"
        }
        self.assertEqual(policy_ports, {"embedder": 8100, "reranker": 8200})

    def test_unsafe_multi_replica_cache_is_rejected(self):
        result = helm_template(
            "--set",
            "embedder.replicaCount=2",
            "--set",
            "embedder.persistence.enabled=true",
            "--set",
            "embedder.strategy.type=RollingUpdate",
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("persistence.multiReplicaSafe=true", result.stderr)

    def test_safe_multi_replica_profile_renders_pdb_and_hard_spread(self):
        result = helm_template(
            "--set",
            "embedder.replicaCount=2",
            "--set",
            "embedder.persistence.enabled=false",
            "--set",
            "embedder.strategy.type=RollingUpdate",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        resources = [resource for resource in yaml.safe_load_all(result.stdout) if resource]
        pdb = next(
            resource
            for resource in resources
            if resource["kind"] == "PodDisruptionBudget"
            and resource["metadata"]["labels"]["app.kubernetes.io/component"] == "embedder"
        )
        self.assertEqual(pdb["spec"]["minAvailable"], 1)

        deployment = next(
            resource
            for resource in resources
            if resource["kind"] == "Deployment"
            and resource["metadata"]["labels"]["app.kubernetes.io/component"] == "embedder"
        )
        spread = deployment["spec"]["template"]["spec"]["topologySpreadConstraints"]
        self.assertEqual(spread[0]["whenUnsatisfiable"], "DoNotSchedule")


if __name__ == "__main__":
    unittest.main()
