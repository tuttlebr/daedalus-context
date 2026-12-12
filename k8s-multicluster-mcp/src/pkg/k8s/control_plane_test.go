package k8s

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"
)

func TestControlPlaneCoverageInBothReports(t *testing.T) {
	for _, test := range []struct {
		name        string
		scheduler   string
		etcd        string
		wantStatus  string
		wantHealthy any
	}{
		{"complete", "ready", "ready", "healthy", true},
		{"denied", "denied", "ready", "unknown", nil},
		{"empty", "empty", "ready", "unknown", nil},
		{"missing readiness", "missing", "ready", "unknown", nil},
		{"missing container", "partial", "ready", "unknown", nil},
		{"unready", "unready", "ready", "unhealthy", false},
		{"unready with partial visibility", "denied", "unready", "unhealthy", false},
		{"no visible components", "all-denied", "all-denied", "unknown", nil},
	} {
		t.Run(test.name, func(t *testing.T) {
			var probes atomic.Int32
			client := newClusterSummaryTestClient(t, func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/json")
				switch r.URL.Path {
				case "/api/v1/nodes":
					fmt.Fprint(w, `{"apiVersion":"v1","kind":"NodeList","items":[{"status":{"conditions":[{"type":"Ready","status":"True"}]}}]}`)
					return
				case "/api/v1/namespaces/kube-system/pods":
				default:
					writeClusterSummaryTestResponse(w, r.URL.Path, "")
					return
				}
				probes.Add(1)
				name := strings.TrimPrefix(r.URL.Query().Get("labelSelector"), "component=")
				state := "ready"
				switch name {
				case "kube-scheduler":
					state = test.scheduler
				case "etcd":
					state = test.etcd
				}
				if state == "denied" || test.scheduler == "all-denied" {
					w.WriteHeader(http.StatusForbidden)
					fmt.Fprint(w, `{"apiVersion":"v1","kind":"Status","status":"Failure","reason":"Forbidden","code":403}`)
					return
				}
				items := []map[string]any{}
				if state != "empty" {
					spec := []map[string]string{{"name": "main"}}
					if state == "partial" {
						spec = append(spec, map[string]string{"name": "sidecar"})
					}
					pod := map[string]any{"metadata": map[string]string{"name": name, "namespace": "kube-system"}, "spec": map[string]any{"containers": spec}}
					if state != "missing" {
						pod["status"] = map[string]any{"containerStatuses": []map[string]any{{"name": "main", "ready": state != "unready"}}}
					}
					items = append(items, pod)
				}
				if err := json.NewEncoder(w).Encode(map[string]any{"apiVersion": "v1", "kind": "PodList", "items": items}); err != nil {
					t.Errorf("encode pod list: %v", err)
				}
			})
			summary, err := client.GetClusterSummary(context.Background(), false)
			if err != nil {
				t.Fatal(err)
			}
			health, err := client.GetClusterHealth(context.Background(), false, false)
			if err != nil {
				t.Fatal(err)
			}
			if probes.Load() != 8 {
				t.Fatalf("read %d component lists, want 8", probes.Load())
			}
			summaryPlane, summaryOK := summary["controlPlane"].(map[string]any)
			healthPlane, healthOK := health["controlPlane"].(map[string]any)
			if !summaryOK || !healthOK {
				t.Fatal("missing control plane report")
			}
			for _, result := range []map[string]any{summaryPlane, healthPlane, health} {
				v, ok := result["healthy"]
				if !ok || v != test.wantHealthy || result["status"] != test.wantStatus {
					t.Fatalf("got %#v, want %s / %v", result, test.wantStatus, test.wantHealthy)
				}
				issues, ok := result["issues"].([]string)
				if test.wantStatus != "healthy" && (!ok || len(issues) == 0) {
					t.Fatalf("missing evidence: %#v", result)
				}
			}
			components, ok := healthPlane["components"].([]map[string]any)
			wantVisible := len(controlPlaneNames)
			for _, state := range []string{test.scheduler, test.etcd} {
				if state == "denied" || state == "empty" {
					wantVisible--
				}
			}
			if test.scheduler == "all-denied" {
				wantVisible = 0
			}
			if !ok || len(components) != wantVisible {
				t.Fatalf("incomplete component report: %#v", healthPlane)
			}
			for _, p := range components {
				if p["name"] == "kube-scheduler" && (test.scheduler == "missing" || test.scheduler == "partial") && p["ready"] != nil {
					t.Fatalf("unexpected readiness: %#v", p)
				}
			}
		})
	}
}
