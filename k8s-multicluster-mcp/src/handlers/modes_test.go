package handlers

import (
	"context"
	"strings"
	"testing"

	"github.com/mark3labs/mcp-go/mcp"
)

// Invalid safety flags must stop before a handler can call its client.
func TestRejectInvalidExecutionModes(t *testing.T) {
	for _, test := range []struct {
		name   string
		call   func(context.Context, mcp.CallToolRequest) (*mcp.CallToolResult, error)
		key    string
		values []any
	}{
		{"install", HelmInstall(nil), "dryRun", []any{true, false, nil, "", "preview"}},
		{"upgrade", HelmUpgrade(nil), "dryRun", []any{true, false, nil, "", "preview"}},
		{"agent", DevopsAgent(nil, false), "readOnly", []any{"true", "false", nil, 1}},
	} {
		t.Run(test.name, func(t *testing.T) {
			for _, val := range test.values {
				request := mcp.CallToolRequest{}
				request.Params.Arguments = map[string]any{
					"releaseName": "sample", "chartName": "example/chart", "prompt": "inspect", test.key: val,
				}
				if _, err := test.call(context.Background(), request); err == nil || !strings.Contains(err.Error(), test.key) {
					t.Errorf("expected %s validation error for %v, got %v", test.key, val, err)
				}
			}
		})
	}
}

func TestHelmDryRunModes(t *testing.T) {
	for _, mode := range []string{"", "client", "server"} {
		args := map[string]any{}
		if mode != "" {
			args["dryRun"] = mode
		}
		if got, err := helmDryRun(args); err != nil || got != mode {
			t.Errorf("dryRun %q yielded %q, %v", mode, got, err)
		}
	}
}

func TestAgentReadOnlyRespectsParentAndCaller(t *testing.T) {
	for _, test := range []struct {
		args  map[string]any
		force bool
		want  bool
	}{
		{nil, false, false},
		{nil, true, true},
		{map[string]any{"readOnly": true}, false, true},
		{map[string]any{"readOnly": false}, false, false},
		{map[string]any{"readOnly": false}, true, true},
	} {
		if got, err := agentReadOnly(test.args, test.force); err != nil || got != test.want {
			t.Errorf("readOnly(%v, %v) yielded %v, %v", test.args, test.force, got, err)
		}
	}
}
