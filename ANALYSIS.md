# Analysis Report: Test Scenarios 04–06

## Scenario 04 (04-test-a.jsonl): Readiness Probe Failures — Bad Deploy

### Diagnosis

**checkout-service** in the `production` namespace is experiencing sustained readiness probe failures across all 5 of its pods (222 Unhealthy events over 8 minutes). The service is effectively down — no pods are passing readiness checks, so Kubernetes has removed all endpoints from the Service, and traffic cannot reach it.

### Evidence

The tool reports a single CRITICAL finding:

- **Reason**: Unhealthy (readiness-probe-failure)
- **Scope**: 5 pods, 222 events, 2024-06-01 10:22:07 → 10:29:56
- **Nodes**: node-2, node-3, node-5 (multi-node, ruling out a node-specific issue)
- **Probe responses**: HTTP 404, connection refused, timeout

The dominant failure mode is **HTTP 404** on the readiness endpoint. Some pods also show "connection refused" (container restarting or not yet listening) and "timeout" (overloaded). The 404 is the key signal: the application is running and responding, but the health-check path returns Not Found. This points to a deployment that changed or removed the endpoint the readiness probe is configured to hit.

A `ScalingReplicaSet` event (1 occurrence) confirms a deployment rollout happened in this window, consistent with a bad deploy as the trigger.

### Suggested Remediation

1. **Immediate**: Roll back the checkout-service Deployment to the previous ReplicaSet revision (`kubectl rollout undo deployment/checkout-service -n production`).
2. **Verify**: Confirm readiness probe path in the Deployment spec matches what the new application version actually serves. The probe likely targets `/healthcheck` but the new code moved or renamed it.
3. **Longer-term**: Add a CI check that validates the health-check endpoint is present before deploying.

### Confidence: **High**

222 events across all 5 pods, the HTTP 404 response, and the timing correlation with a ScalingReplicaSet event leave little doubt. The only thing that would raise confidence further is confirming the rollout timestamp and checking `kubectl rollout history`.

---

## Scenario 05 (05-test-b.jsonl): Node Disk Pressure — Mass Eviction

### Diagnosis

**node-4** has entered DiskPressure condition, triggering mass eviction of pods across multiple namespaces. 10 pods were evicted from node-4, spanning the `data`, `production`, and `staging` namespaces. The node's kubelet is aggressively reclaiming disk by killing pods.

### Evidence

The tool reports two correlated CRITICAL findings:

1. **NodeHasDiskPressure on node-4** (1 event at 10:15:00): "Node node-4 status is now: NodeHasDiskPressure"
2. **Evicted on node-4** (10 pods, 10 events, 10:15:15 → 10:19:56): "The node had condition: [DiskPressure]."

Evicted pods include:
- `data` namespace: data-pipeline (3 pods), batch-reporter (1 pod), metrics-collector (2 pods)
- `production` namespace: auth-service (1 pod), inventory-service (2 pods)
- `staging` namespace: notification-service (1 pod)

The evictions all occur on node-4 and all cite DiskPressure as the condition. The cross-namespace spread confirms this is a node-level issue, not a workload-specific one. One additional eviction in the `data` namespace on node-2 (memory pressure) is unrelated and correctly suppressed as transient.

### Suggested Remediation

1. **Immediate**: SSH into node-4 and identify disk consumption: `df -h`, check `/var/log`, `/var/lib/docker` (or containerd), and `/var/lib/kubelet`. Look for runaway container logs, large images, or ephemeral storage abuse.
2. **Quick fix**: `docker system prune` / `crictl rmi --prune` to reclaim unused images. Truncate or rotate oversized log files.
3. **Longer-term**: Set up disk usage monitoring/alerting on nodes. Configure log rotation. Consider ephemeral storage limits on pods.

### Confidence: **High**

The NodeHasDiskPressure event directly precedes the mass eviction wave, all on node-4, across three namespaces. The causal chain is unambiguous. Would confirm by checking `kubectl describe node node-4` for current conditions and `du -sh` on the node's key directories.

---

## Scenario 06 (06-test-c.jsonl): Cluster Capacity Exhaustion — Insufficient CPU

### Diagnosis

The **data-pipeline** deployment in the `data` namespace is attempting to scale up, but all 6 pods are stuck in Pending — the scheduler cannot place them anywhere. The cluster has exhausted its CPU capacity (and on some nodes, memory too). 177 FailedScheduling events over 10 minutes confirm this is a sustained cluster-wide capacity issue.

### Evidence

The tool reports two CRITICAL findings (split by scheduling constraint signature):

1. **FailedScheduling — CPU only**: 6 pods, 133 events, 10:20:04 → 10:29:59. Message: "0/6 nodes are available: 6 Insufficient cpu."
2. **FailedScheduling — CPU + memory**: 6 pods, 44 events, 10:20:05 → 10:29:44. Message: "0/6 nodes are available: 3 Insufficient cpu, 3 Insufficient memory."

Key observations:
- 0/6 nodes can accommodate the pods — this is **cluster-wide**, not a single-node problem.
- The dominant constraint is CPU (all 6 nodes lack sufficient CPU). On some retries, 3 of the 6 nodes additionally lack memory.
- "No preemption victims found" / "Preemption is not helpful for scheduling" — even priority-based preemption cannot free resources, meaning the existing workloads are already at or above the requesting pod's priority.
- The `ScalingReplicaSet` event (1 occurrence) suggests the data-pipeline Deployment scaled its ReplicaSet, but the new pods cannot be placed.

### Suggested Remediation

1. **Immediate**: Check if a recent scaling operation or new deployment consumed unexpected capacity: `kubectl top nodes`, `kubectl describe nodes | grep -A5 "Allocated resources"`.
2. **Scale up**: Add nodes to the cluster, or if using a cluster autoscaler, verify it is enabled and has headroom to scale the node pool.
3. **Free capacity**: Identify and reduce over-provisioned workloads. Check if the data-pipeline pods have excessive CPU requests that could be lowered.
4. **Longer-term**: Enable cluster autoscaler if not already running. Set resource quotas per namespace to prevent runaway scaling.

### Confidence: **High**

177 FailedScheduling events with "0/6 nodes are available" across 6 pending pods is definitive cluster capacity exhaustion. The consistent "Insufficient cpu" message across all retries confirms CPU as the bottleneck. Would confirm by examining `kubectl top nodes` and recent deployment/HPA changes that triggered the scale-up.
