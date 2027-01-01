package handlers

import (
	"encoding/json"
	"fmt"
	"maps"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"sync/atomic"
	"testing"

	"github.com/mark3labs/mcp-go/mcp"
	"github.com/tuttlebr/kubernetes-mcp-server/pkg/k8s"
	"github.com/tuttlebr/kubernetes-mcp-server/tools"
	appsv1 "k8s.io/api/apps/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	"k8s.io/apimachinery/pkg/types"
)

func TestWorkloadPreconditionSchemas(t *testing.T) {
	for _, tool := range []mcp.Tool{tools.RolloutRestartTool(), tools.ScaleResourceTool()} {
		for _, name := range []string{"expectedUID", "expectedResourceVersion"} {
			property, ok := tool.InputSchema.Properties[name].(map[string]any)
			if !ok || property["type"] != "string" || slices.Contains(tool.InputSchema.Required, name) {
				t.Errorf("%s must advertise %s as an optional string", tool.Name, name)
			}
		}
	}
}

// Use the real client-go discovery and patch transports against a disposable API.
func workloadClient(t *testing.T, patch http.HandlerFunc) *k8s.Client {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch r.URL.Path {
		case "/api":
			fmt.Fprint(w, `{"kind":"APIVersions","apiVersion":"v1","versions":["v1"]}`)
		case "/api/v1":
			fmt.Fprint(w, `{"groupVersion":"v1","resources":[]}`)
		case "/apis":
			fmt.Fprint(w, `{"kind":"APIGroupList","apiVersion":"v1","groups":[{"name":"apps","versions":[{"groupVersion":"apps/v1","version":"v1"}],"preferredVersion":{"groupVersion":"apps/v1","version":"v1"}}]}`)
		case "/apis/apps/v1":
			fmt.Fprint(w, `{"groupVersion":"apps/v1","resources":[{"name":"deployments","kind":"Deployment","namespaced":true}]}`)
		case "/apis/apps/v1/namespaces/test/deployments/app":
			if r.Method == http.MethodPatch {
				patch(w, r)
				return
			}
			fallthrough
		default:
			t.Errorf("unexpected request: %s %s", r.Method, r.URL.Path)
			http.NotFound(w, r)
		}
	}))
	t.Cleanup(server.Close)
	config := fmt.Sprintf(`apiVersion: v1
kind: Config
clusters:
- name: fake
  cluster:
    server: %s
contexts:
- name: fake
  context:
    cluster: fake
    user: fake
current-context: fake
users:
- name: fake
  user: {}
`, server.URL)
	path := filepath.Join(t.TempDir(), "config")
	if err := os.WriteFile(path, []byte(config), 0600); err != nil {
		t.Fatal(err)
	}
	client, err := k8s.NewClient(path)
	if err != nil {
		t.Fatal(err)
	}
	return client
}

func TestWorkloadPreconditions(t *testing.T) {
	for _, op := range []string{"rolloutRestart", "scaleResource"} {
		for _, tc := range []struct {
			name   string
			args   map[string]any
			status int
		}{
			{"legacy", nil, 200},
			{"current", map[string]any{"expectedUID": "original", "expectedResourceVersion": "42"}, 200},
			{"stale version", map[string]any{"expectedUID": "original", "expectedResourceVersion": "41"}, 409},
			{"same name replacement", map[string]any{"expectedUID": "previous", "expectedResourceVersion": "42"}, 422},
			{"missing version", map[string]any{"expectedUID": "original"}, 0},
			{"missing UID", map[string]any{"expectedResourceVersion": "42"}, 0},
			{"null UID", map[string]any{"expectedUID": nil, "expectedResourceVersion": "42"}, 0},
			{"blank UID", map[string]any{"expectedUID": " ", "expectedResourceVersion": "42"}, 0},
			{"wrong type", map[string]any{"expectedUID": "original", "expectedResourceVersion": 42}, 0},
			{"empty version", map[string]any{"expectedUID": "original", "expectedResourceVersion": ""}, 0},
			{"unconditional version", map[string]any{"expectedUID": "original", "expectedResourceVersion": "00"}, 0},
		} {
			t.Run(op+"/"+tc.name, func(t *testing.T) {
				var sends atomic.Int32
				client := workloadClient(t, func(w http.ResponseWriter, r *http.Request) {
					sends.Add(1)
					var patch appsv1.Deployment
					if err := json.NewDecoder(r.Body).Decode(&patch); err != nil {
						t.Error(err)
						return
					}
					checkWorkloadPatch(t, op, r.Header.Get("Content-Type"), &patch, tc.args)
					// Model optimistic concurrency and UID immutability independently.
					switch {
					case patch.ResourceVersion != "" && patch.ResourceVersion != "42":
						w.WriteHeader(http.StatusConflict)
						fmt.Fprint(w, `{"kind":"Status","apiVersion":"v1","status":"Failure","reason":"Conflict","code":409}`)
					case patch.UID != "" && patch.UID != "original":
						w.WriteHeader(http.StatusUnprocessableEntity)
						fmt.Fprint(w, `{"kind":"Status","apiVersion":"v1","status":"Failure","reason":"Invalid","code":422}`)
					default:
						fmt.Fprint(w, `{"kind":"Deployment","apiVersion":"apps/v1","spec":{"template":{}}}`)
					}
				})
				args := map[string]any{"kind": "Deployment", "name": "app", "namespace": "test"}
				call := RolloutRestart(client)
				if op == "scaleResource" {
					args["replicas"] = float64(3)
					call = ScaleResource(client)
				}
				maps.Copy(args, tc.args)
				req := mcp.CallToolRequest{}
				req.Params.Arguments = args
				_, err := call(t.Context(), req)
				if tc.status == 0 {
					if err == nil || sends.Load() != 0 {
						t.Fatalf("invalid pair reached API: sends %d, err %v", sends.Load(), err)
					}
					return
				}
				if sends.Load() != 1 || (tc.status == 200 && err != nil) ||
					(tc.status == 409 && !apierrors.IsConflict(err)) || (tc.status == 422 && !apierrors.IsInvalid(err)) {
					t.Fatalf("expected one patch with status %d, got %d attempts and %v", tc.status, sends.Load(), err)
				}
			})
		}
	}
}

func checkWorkloadPatch(t *testing.T, op, contentType string, patch *appsv1.Deployment, args map[string]any) {
	t.Helper()
	wantType := types.StrategicMergePatchType
	if op == "scaleResource" {
		wantType = types.MergePatchType
		if patch.Spec.Replicas == nil || *patch.Spec.Replicas != 3 {
			t.Error("missing scale mutation")
		}
	} else if patch.Spec.Template.Annotations["kubectl.kubernetes.io/restartedAt"] == "" {
		t.Error("missing restart mutation")
	}
	if contentType != string(wantType) {
		t.Errorf("unexpected patch type %q", contentType)
	}
	uid, _ := args["expectedUID"].(string)
	version, _ := args["expectedResourceVersion"].(string)
	if string(patch.UID) != uid || patch.ResourceVersion != version {
		t.Errorf("patch got UID %q and version %q, want %q and %q", patch.UID, patch.ResourceVersion, uid, version)
	}
}

func TestScaleResourceReplicaCount(t *testing.T) {
	for _, replicas := range []float64{0, 2147483647, -1, 0.5, 4294967296} {
		t.Run(fmt.Sprint(replicas), func(t *testing.T) {
			var sends atomic.Int32
			client := workloadClient(t, func(w http.ResponseWriter, r *http.Request) {
				sends.Add(1)
				var patch appsv1.Deployment
				if err := json.NewDecoder(r.Body).Decode(&patch); err != nil {
					t.Error(err)
					return
				}
				if patch.Spec.Replicas == nil || float64(*patch.Spec.Replicas) != replicas {
					t.Errorf("scale patch changed the requested replica count %v", replicas)
				}
				fmt.Fprint(w, `{"kind":"Deployment","apiVersion":"apps/v1"}`)
			})
			req := mcp.CallToolRequest{}
			req.Params.Arguments = map[string]any{"kind": "Deployment", "name": "app", "namespace": "test", "replicas": replicas}
			_, err := ScaleResource(client)(t.Context(), req)
			if replicas == 0 || replicas == 2147483647 {
				if err != nil || sends.Load() != 1 {
					t.Fatalf("valid scale sent %d patches: %v", sends.Load(), err)
				}
			} else if err == nil || sends.Load() != 0 {
				t.Fatalf("invalid replica count sent %d patches: %v", sends.Load(), err)
			}
		})
	}
}
