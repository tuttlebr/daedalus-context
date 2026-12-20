# Hue MCP LAN access

The `hue-mcp` component installs the `hue-mcp-external` Helm release in the
same namespace as `hue-mcp-server`. Its [chart](chart/values.yaml) selects the
existing Hue pods by name and instance and directs TCP traffic to their
named `http` port. The original release owns the Deployment, internal Service,
bridge configuration, bearer token and HTTP host allowlist.

## LAN clients

Use `http://hue-mcp-server:30082/mcp` with the Hue bearer token. On a LAN
client, resolve `hue-mcp-server` to a Kubernetes node through local DNS or a
hosts entry. Clients that connect by node IP can instead send the HTTP header
`Host: hue-mcp-server`. Hue rejects an unrecognized host with HTTP 421.

After configuring name resolution, run the following from a LAN client with
the existing `HUE_MCP_TOKEN` in its environment. The probe initializes MCP and
lists tools without changing any lights.

```bash
MCP_URL=http://hue-mcp-server:30082/mcp MCP_TOKEN_ENV=HUE_MCP_TOKEN \
  python3 scripts/check_mcp_contract.py
```

## Operations

Follow the [root deployment guide](../docs/deployment.md#external-mcp-network-prerequisite)
for the client network, fixed port settings and rollback. From the repository
root, `make update COMPONENTS=hue-mcp` reconciles the Service and Cilium policy.
With external access disabled the Service becomes internal and the additional
ingress policy disappears. The original Hue endpoint stays in place.

`make health-dependencies COMPONENTS=hue-mcp` checks for a ready backend on
port 8000. `make health-integration COMPONENTS=hue-mcp` checks the Agent's
existing internal connection. Verify the LAN path separately.
