"""Check the LAN ports, pod ingress and internal Service paths together."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
# Chart directory, Context release, existing workload, Service port, LAN port.
SERVERS = (
    ("k8s-multicluster-mcp", "k8s-mcp-server", "k8s-mcp-server", 8080, 30800),
    ("unifi-network-mcp", "unifi-network-mcp-server", "unifi-network-mcp-server", 8080, 30081),
    ("hue-mcp", "hue-mcp-external", "hue-mcp-server", 8000, 30082),
)


def render(directory, release, *settings):
    command = ["helm", "template", release, str(ROOT / directory / "chart"), "-n", "daedalus"]
    for setting in settings:
        command.extend(["--set", "service.external." + setting])
    return subprocess.run(command, capture_output=True, text=True)


def planned_upgrades(target, *settings):
    result = subprocess.run(
        ["make", "--no-print-directory", "-n", target, *settings],
        cwd=ROOT, env={"PATH": os.environ["PATH"]},
        text=True, capture_output=True, check=True,
    )
    return [
        shlex.split(line) for line in result.stdout.replace("\\\n", " ").splitlines()
        if line.startswith("helm upgrade ")
    ]


class McpExposureTests(unittest.TestCase):
    def test_single_server_override_does_not_touch_the_other_releases(self):
        command, = planned_upgrades(
            "configure-mcp-ports", "COMPONENTS=hue-mcp", "HUE_MCP_NODE_PORT=30123"
        )
        self.assertIn("hue-mcp-external", command)
        self.assertIn("service.external.enabled=true", command)
        self.assertIn("service.external.nodePort=30123", command)

    def test_port_changes_keep_installed_server_values_and_reconcile_all_three_releases(self):
        for target, setting, enabled in (
            ("configure-mcp-ports", "true", "true"),
            ("configure-mcp-ports", "false", "false"),
            ("enable-external-mcp", "false", "true"),
        ):
            with self.subTest(target=target, setting=setting):
                upgrades = planned_upgrades(
                    target, f"MCP_EXTERNAL_ENABLED={setting}", "MCP_EXTERNAL_CLIENT_CIDR=192.0.2.0/24"
                )
                self.assertEqual(len(upgrades), len(SERVERS))
                for command, (_, release, workload, _, node_port) in zip(upgrades, SERVERS):
                    self.assertIn(release, command)
                    self.assertIn(f"service.external.nodePort={node_port}", command)
                    self.assertIn(f"service.external.enabled={enabled}", command)
                    if enabled == "true":
                        self.assertIn("service.external.sourceRanges={192.0.2.0/24}", command)
                        self.assertNotIn("--wait", command)
                    if release == workload:
                        self.assertIn("--reuse-values", command)
                        self.assertNotIn("--install", command)
                        self.assertFalse(any(arg.startswith(("image.", "server.", "controller."))
                                             for arg in command))
                    else:
                        self.assertIn("--install", command)

    def test_lan_service_and_forwarded_traffic_use_the_existing_http_backend(self):
        for directory, release, workload, port, node_port in SERVERS:
            with self.subTest(release=release):
                result = render(directory, release)
                self.assertEqual(result.returncode, 0, result.stderr)
                resources = [r for r in yaml.safe_load_all(result.stdout) if r]
                service, = [r for r in resources if r["kind"] == "Service"]
                self.assertEqual(service["metadata"]["name"], release)
                self.assertEqual(service["metadata"]["annotations"]["service.cilium.io/src-ranges-policy"], "allow")
                spec = service["spec"]
                self.assertEqual(spec["type"], "LoadBalancer")
                self.assertEqual(spec["loadBalancerClass"], "daedalus.ai/nodeport-only")
                self.assertIs(spec["allocateLoadBalancerNodePorts"], True)
                self.assertEqual(spec["loadBalancerSourceRanges"], ["192.168.1.0/24"])
                self.assertEqual(spec["sessionAffinity"], "ClientIP")
                self.assertEqual(spec["ports"], [{
                    "name": "http", "port": port, "targetPort": "http",
                    "protocol": "TCP", "nodePort": node_port,
                }])
                self.assertEqual(spec["selector"], {
                    "app.kubernetes.io/name": workload,
                    "app.kubernetes.io/instance": workload,
                })
                forwarded = [
                    rule for r in resources if r["kind"] == "CiliumNetworkPolicy"
                    and r["spec"]["endpointSelector"]["matchLabels"] == spec["selector"]
                    for rule in r["spec"].get("ingress", [])
                    if "world" in rule.get("fromEntities", [])
                ]
                self.assertEqual(forwarded, [{
                    "fromEntities": ["host", "remote-node", "world"],
                    "toPorts": [{"ports": [{"port": str(port), "protocol": "TCP"}]}],
                }])
                if workload != release:
                    # Hue's original release still owns its Deployment, ClusterIP and credentials.
                    self.assertCountEqual([r["kind"] for r in resources], ["Service", "CiliumNetworkPolicy"])

    def test_internal_mode_drops_external_ingress_and_keeps_the_http_port(self):
        for directory, release, _, port, _ in SERVERS:
            with self.subTest(release=release):
                result = render(directory, release, "enabled=false")
                self.assertEqual(result.returncode, 0, result.stderr)
                resources = [r for r in yaml.safe_load_all(result.stdout) if r]
                service, = [r for r in resources if r["kind"] == "Service"]
                spec = service["spec"]
                self.assertEqual(spec["type"], "ClusterIP")
                self.assertNotIn("loadBalancerClass", spec)
                self.assertNotIn("loadBalancerSourceRanges", spec)
                self.assertNotIn("nodePort", spec["ports"][0])
                self.assertEqual(spec["ports"][0]["port"], port)
                for resource in resources:
                    if resource["kind"] == "CiliumNetworkPolicy":
                        for rule in resource["spec"].get("ingress", []):
                            self.assertNotIn("world", rule.get("fromEntities", []))

    def test_verifier_accepts_rendered_overrides_for_each_server(self):
        for directory, release, _, port, node_port in SERVERS:
            with self.subTest(release=release):
                result = render(directory, release, "nodePort=30123", "sourceRanges={192.0.2.0/24}")
                self.assertEqual(result.returncode, 0, result.stderr)
                service, = [r for r in yaml.safe_load_all(result.stdout) if r and r["kind"] == "Service"]
                command = [
                    sys.executable, str(ROOT / "scripts/verify-external-mcp-service.py"),
                    "--source-range", "192.0.2.0/24", "--service-port", str(port), "--node-port",
                ]
                for expected, status in ((30123, 0), (node_port, 1)):
                    check = subprocess.run(
                        [*command, str(expected)], input=json.dumps(service), text=True, capture_output=True
                    )
                    self.assertEqual(check.returncode, status, check.stderr)
                    if status:
                        self.assertIn(f"nodePort {node_port}", check.stderr)

    def test_external_mode_rejects_automatic_ports_and_missing_client_ranges(self):
        for directory, release, *_ in SERVERS:
            for setting in ("nodePort=0", "nodePort=null", "nodePort=", "nodePort=65536",
                            "sourceRanges=null", "sourceRanges={}"):
                with self.subTest(release=release, setting=setting):
                    result = render(directory, release, "enabled=true", setting)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(setting.split("=")[0], result.stderr)
