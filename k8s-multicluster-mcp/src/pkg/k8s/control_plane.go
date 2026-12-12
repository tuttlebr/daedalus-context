package k8s

import (
	"context"
	"fmt"

	corev1 "k8s.io/api/core/v1"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
)

type observedHealth string

const (
	healthy       observedHealth = "healthy"
	unhealthy     observedHealth = "unhealthy"
	unknownHealth observedHealth = "unknown"
)

// An observed failure is conclusive even when another observation is missing.
func (h observedHealth) combine(other observedHealth) observedHealth {
	if h == unhealthy || other == unhealthy {
		return unhealthy
	}
	if h == unknownHealth || other == unknownHealth {
		return unknownHealth
	}
	return healthy
}

func (h observedHealth) nullableBool() any {
	if h == unknownHealth {
		return nil
	}
	return h == healthy
}

func conditionHealth(status corev1.ConditionStatus) observedHealth {
	switch status {
	case corev1.ConditionTrue:
		return healthy
	case corev1.ConditionFalse:
		return unhealthy
	default:
		return unknownHealth
	}
}

func nodeReadiness(node *corev1.Node) observedHealth {
	for _, condition := range node.Status.Conditions {
		if condition.Type == corev1.NodeReady {
			return conditionHealth(condition.Status)
		}
	}
	return unknownHealth
}

func controlPlanePodReadiness(pod *corev1.Pod) observedHealth {
	if pod.Status.Phase == corev1.PodFailed {
		return unhealthy
	}
	status := healthy
	for _, condition := range pod.Status.Conditions {
		if condition.Type == corev1.PodReady {
			status = conditionHealth(condition.Status)
			break
		}
	}
	observed := make(map[string]bool, len(pod.Status.ContainerStatuses))
	for i := range pod.Status.ContainerStatuses {
		container := &pod.Status.ContainerStatuses[i]
		if !container.Ready {
			return unhealthy
		}
		observed[container.Name] = true
	}
	if len(observed) == 0 {
		return status.combine(unknownHealth)
	}
	for i := range pod.Spec.Containers {
		container := &pod.Spec.Containers[i]
		if !observed[container.Name] {
			return status.combine(unknownHealth)
		}
	}
	return status
}

var controlPlaneNames = [...]string{"kube-apiserver", "kube-controller-manager", "kube-scheduler", "etcd"}

type controlPlaneSnapshot [len(controlPlaneNames)]struct {
	pods *corev1.PodList
	err  error
}

// Submit these reads to the same bounded task pool as the other cluster checks.
func (s *controlPlaneSnapshot) readTasks(ctx context.Context, c *Client) []func() {
	tasks := make([]func(), 0, len(s))
	for i, name := range controlPlaneNames {
		tasks = append(tasks, func() {
			s[i].pods, s[i].err = c.clientset.CoreV1().Pods("kube-system").List(ctx, metav1.ListOptions{
				LabelSelector: "component=" + name,
			})
		})
	}
	return tasks
}

func (s *controlPlaneSnapshot) report(details bool) (observedHealth, map[string]any) {
	overall := healthy
	var issues []string
	components := []map[string]any{}
	for i, read := range s {
		name := controlPlaneNames[i]
		switch {
		case read.err != nil:
			overall = overall.combine(unknownHealth)
			issues = append(issues, fmt.Sprintf("%s: pod list unavailable (%s)", name, apierrors.ReasonForError(read.err)))
		case read.pods == nil || len(read.pods.Items) == 0:
			overall = overall.combine(unknownHealth)
			issues = append(issues, name+": no component pods visible")
		default:
			for j := range read.pods.Items {
				pod := &read.pods.Items[j]
				ready := controlPlanePodReadiness(pod)
				overall = overall.combine(ready)
				switch ready {
				case unhealthy:
					issues = append(issues, pod.Name+" not ready")
				case unknownHealth:
					issues = append(issues, fmt.Sprintf("%s: readiness unavailable for %s", name, pod.Name))
				}
				if details {
					components = append(components, map[string]any{
						"name": pod.Name, "namespace": pod.Namespace, "phase": string(pod.Status.Phase), "ready": ready.nullableBool(),
					})
				}
			}
		}
	}
	result := map[string]any{"status": string(overall), "healthy": overall.nullableBool()}
	if details {
		result["components"] = components
	}
	if len(issues) > 0 {
		result["issues"] = issues
	}
	return overall, result
}
