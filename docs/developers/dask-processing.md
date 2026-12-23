# DPR execution: Kubernetes Jobs and Dask

This page describes how RS-Python runs DPR processors and SAFE to Zarr conversions, in cluster and local modes.
Each execution has a **dedicated Kubernetes Job**, using the image selected by the user's Dask Gateway cluster.
The REST service orchestrates the Job; it does not host the processor or submit its driver as a Dask task.

This is the architecture originally called **solution D**. The public OGC API - Processes interface and Prefect
flows are preserved. The [short history](#why-this-architecture) explains the change from the previous system.
Operational limitations are listed in [Implementation status and remaining work](#implementation-status-and-remaining-work).

## Vocabulary

| Term | Meaning |
|---|---|
| **Processor** | Scientific program built on EOPF-CPM, reading input products and writing output products. |
| **EOPF-CPM** | Earth Observation Processing Framework - Core Python Modules. It executes processors from a YAML payload. |
| **Payload** | Configuration of one execution: products, parameters, workflow and Dask context. |
| **Driver** | The main EOPF process: it builds the computation, submits tasks, gathers results and finalises products. Some work and large allocations can happen in the driver itself. |
| **Dask cluster** | A scheduler and workers. The scheduler distributes computation tasks to workers. |
| **Dask Gateway** | Creates and lists clusters. A cluster instance identifies a running cluster; its label is a human-readable selection aid. |
| **Kubernetes Job / Pod** | The Job tracks completion of an execution; its Pod runs the standalone runner and processor subprocess. |
| **OGC job** | The execution record exposed by rs-dpr-service. Its identifier determines the Kubernetes name `dpr-<job-id>`. |
| **Prefect task** | A workflow step, such as `run_processor`, which calls and monitors the service. It is not the Kubernetes Job. |

## Overview and responsibilities

```mermaid
flowchart TB
    notebook["Notebook / cluster initialisation"] --> gateway["Dask Gateway"]
    gateway --> cluster["Existing Dask cluster: scheduler + workers"]
    flow["Prefect flow"] -- "Payload and configuration" --> s3["S3 object storage"]
    flow -- "OGC API request, cluster selection" --> service["rs-dpr-service"]
    service -- "Resolve cluster and configured image" --> gateway
    service -- "Create Job + per-run Secret" --> api["Kubernetes API"]
    api --> job["Dedicated runner Pod, using the cluster image"]
    service -. "Job status and Pod logs" .-> api
    job <-->|"Configuration, products, reports"| s3
    job -- "EOPF processing tasks" --> cluster
    cluster <-->|"Products and temporary data"| s3
    service -- "Status and SSE logs" --> flow
```

- The **notebook or administrator** creates the cluster before execution. The service does not create or resize
  the Gateway cluster for each processing.
- The **Prefect flow** prepares the payload and calls the service. Publication in the catalogue is a later flow
  operation: a successful runner Job does not guarantee that the whole flow, including publication, will succeed.
- **rs-dpr-service** resolves the cluster, selects its configured image, creates and monitors the Job, stores
  execution status in PostgreSQL and exposes logs through server-sent events (SSE).
- The **EOPF runner** prepares the payload and starts the driver in the Job Pod. EOPF connects to the existing
  Gateway cluster; workers execute its distributed tasks.
- The **conversion runner** uses the same Job launcher, but computes locally inside its CPM Pod, not on Gateway
  workers. See [SAFE to Zarr conversions](#safe-to-zarr-conversions).

The shared launcher is `ProcessingJobLauncher` in
[`processing_job.py`](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/rs_dpr_service/processing_job.py).
The runners are in
[`rs_dpr_service/runner`](https://github.com/RS-PYTHON/rs-dpr-service/tree/develop/rs_dpr_service/runner).
`dask/call_dask.py` remains responsible for tasktable retrieval and worker-side helpers, not processor execution.

## Processor execution

The sequence below shows a successful execution; status polling and log relay run concurrently with the runner.

```mermaid
sequenceDiagram
    participant F as Prefect flow
    participant S as rs-dpr-service
    participant G as Dask Gateway
    participant K as Kubernetes API
    participant R as Runner Pod
    participant O as S3 storage
    participant D as Dask scheduler / workers
    F->>O: Write payload and configuration
    F->>S: POST /processes/{processor}/execution
    S-->>F: OGC job identifier
    S->>G: Resolve cluster instance and options.image
    S->>K: Create per-run Secret, then Job
    S->>K: Attach Secret ownership to Job
    K->>R: Start Pod using selected image
    par Runner execution
        R->>O: Download configuration
        R->>R: Prepare credentials and Dask context
        R->>D: Storage-access checks on active workers
        R->>R: Validate payload and start EOPF subprocess
        R->>D: EOPF submits computation tasks
        D->>O: Read inputs / write products
        D-->>R: Computation results
        R->>O: Finalise products and upload reports
        R-->>K: Runner exits
    and Monitoring
        loop During execution
            S->>K: Poll Job / Pod status and follow Pod logs
            S-->>F: SSE logs and OGC status
        end
    end
```

Each Job is monitored by an asynchronous task. Synchronous Kubernetes calls use a dedicated thread pool, but
the monitor sleeps asynchronously between checks without holding a polling thread. Dask/Gateway operations use
another pool, separate from the API's default pool. See
[Asynchronous Job monitoring](../rs-dpr-service/docs/doc/index.md#asynchronous-job-monitoring) for the
before/after diagram, pool limits and remaining timeout caveats.

### Payload and storage

The request supplies `s3_config_dir`, `payload_subpath`, `s3_report_dir` and cluster selection/authentication.
The runner downloads configuration from S3, or uses a configured local directory, then prepares the payload's
`DaskContext` with `reuse_cluster` pointing to the existing cluster. It starts EOPF in a subprocess so output can be
captured and SIGTERM forwarded.

Before EOPF starts, storage access is checked in the driver and on the currently active workers. These are short
Dask operations, not a long-running driver task. Workflow-step `parameters.temporary_path` can be worker-only
(for example S3L0 chunk staging); the driver does not need that mount. Product paths and EOPF general temporary
folders have their own checks. Workers added or replaced later are not covered by this initial check.
See the [payload contract](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/docs/doc/index.md#payload-file).

Local paths are not automatically shared between the flow, driver and workers. Configure the required volumes
and mount paths in each environment. Use distinct payload/report locations per execution: the service does not
automatically isolate user-provided S3 destinations. A SIGKILL or OOM kill can prevent current reports from being
uploaded; reusing a destination can leave reports from an earlier execution.

### Driver and worker resources are separate

The driver has its own Pod memory/CPU budget. Increasing Dask worker memory does **not** increase driver memory,
and increasing Job memory does not help an undersized worker. EOPF can gather large results or allocate memory
during graph construction, staging and output finalisation in the driver.

| Setting | Shared service default | Local Compose override |
|---|---|---|
| CPU request / limit | `500m` / `1` | `500m` / `1` |
| Memory request / limit | `16Gi` / `16Gi` by default; `32Gi` / `32Gi` for S1L0, S3L1OLCI and S3L2OLCI | `4Gi` / `4Gi` |
| Automatic Job retries | `backoffLimit: 0` | Same |
| Container restart | `restartPolicy: Never` | Same |
| Finished Job retention | `ttlSecondsAfterFinished: 86400` (24 hours) | Same |
| Execution deadline / startup timeout | Not set by default | Not set by default |

The shared template applies to all processors and conversions unless the configuration supplies an override for
their normalized processor name. The default file sets overrides for `s1l0`, `s3l1olci` and `s3l2olci`; local mode
supplies a separate file with no overrides. These are starting values, not a guarantee that every full product fits.
CPU requests and limits differ, so the template does not provide Kubernetes Guaranteed QoS.

Size the driver, workers and temporary disk independently using representative products. Compare Pod/cgroup
memory with Dask worker metrics: the Dask dashboard does not show the driver Pod's memory. Grafana samples may
miss a fast allocation immediately before an OOM kill; check the container's termination reason as well.
Requests must fit the node's **allocatable resources minus existing requests**, not just its advertised RAM.
A `Pending` Pod with `Insufficient memory` has not started processing.

## SAFE to Zarr conversions

The `conv_safe_zarr` process resolves the selected CPM3 cluster's `options["image"]`, then uses the same
`ProcessingJobLauncher`, Job template, S3 Secret, logs, status monitoring and cancellation as EOPF processing.
The cluster is an **image-selection mechanism** here: conversion does not connect to its scheduler or require
scaled-up Gateway workers.

```mermaid
flowchart LR
    service["rs-dpr-service"] -- "Resolve CPM image" --> gateway["Dask Gateway"]
    service -- "Create and monitor Job" --> job["CPM Pod: conversion_runner"]
    job --> converter["safe_to_zarr subprocess: local threaded Dask"]
    s3["S3: SAFE input / Zarr output"] <-->|"Stage locally / upload"| converter
    job -- "JSON in termination message" --> service
```

The command is `python -u -m rs_dpr_service.runner.conversion_runner`. It stages the SAFE and Zarr locally and
uses EOPF's threaded Dask scheduler, with `DASK_NUM_WORKERS=1` by default to limit simultaneous large TIFF
allocations. A value configured in the Job template is preserved.

For conversions the Job budget covers **all computation**. Provide disk-backed temporary storage large enough
for SAFE and Zarr together; an in-memory volume also consumes the Pod memory budget. A template volume and
`TMPDIR` can move staging to a suitable disk.

Results are not extracted from logs: the subprocess writes JSON to a temporary file, and the runner writes the
result to `/dev/termination-log`. Kubernetes limits this message to **4096 bytes**. Oversized, missing, malformed
or incomplete results fail explicitly. The service persists the validated result in the OGC job message.
Output data can already exist when result transport fails; inspect the target before retrying.
See the [conversion contract](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/docs/doc/index.md#safe-to-zarr-conversion)
for inputs, output naming, Zarr versions and the S1 SLC compatibility adaptation.

## Images and version compatibility

Both runners are packaged in Dask base images by
[rs-workflow-env](https://github.com/RS-PYTHON/rs-workflow-env/blob/develop/docs/dask_images.md).
The build copies only the required rs-dpr-service modules into `/opt/eopf-runner`, exposes them through a
site-packages `.pth` file and resolves their dependencies with the Dask/Gateway dependencies. It does **not**
install the full REST service and its database stack in processor images.

The derived processor/CPM image supplies EOPF and the scientific code. The launcher selects the image from the
Gateway cluster report, not from a processor-name-to-image mapping. Use immutable tags or digests: the same
mutable tag on two nodes does not guarantee the same image contents.

Changes to runner sources require rebuilding **base images, then derived processor/CPM images**, and selecting
the rebuilt image through Gateway before deploying a service that requires it. Updating the service image alone
does not update runners already baked into other images.

The driver and workers get their Python/Dask environment from the selected image. However, **complete service
version decoupling is not implemented**: dynamic tasktable retrieval still creates a Dask client, uploads helpers
and executes code on workers. Compatible service/worker Python and Dask versions are still required for that path.
Existing version-specific service builds and routes must not be removed solely because execution now uses Jobs.

## Configuration and infrastructure

The service reads the `template` mapping from
[`config/processing_job.yaml`](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/config/processing_job.yaml).
The launcher sets names, labels, image, command and runtime environment in the parsed manifest; other template
settings (resources, volumes, placement, pull secrets, optional deadlines) remain deployment configuration.
The optional top-level `resources` mapping overrides selected request/limit quantities per processor. For example,
`resources.s1l0.requests.memory` and `resources.s1l0.limits.memory` are `32Gi` in the default file; all unspecified
quantities are inherited from the template. There is no `driver_resources` or `driver_pod_overrides` setting.
The default file also assigns `32Gi` memory requests and limits to `s3l1olci` and `s3l2olci`.

| Variable / chart value | Purpose |
|---|---|
| `DPR_PROCESSING_JOB_NAMESPACE` | Job namespace, default `processing`. |
| `DPR_PROCESSING_JOB_CONFIG` | Path to the template, default `config/processing_job.yaml`. |
| `DPR_PROCESSING_JOB_S3_SECRET` | Required existing Secret containing `S3_ACCESSKEY` and `S3_SECRETKEY`. |
| `DPR_PROCESSING_JOB_POLL_SECONDS` | Job polling interval, default `5` seconds. |
| Helm `processingJob.config` | Replaces the entire configuration file, including the template and per-processor overrides. |
| Helm `processingJob.s3SecretName` | Selects the S3 Secret; defaults to the chart's OBS Secret. |

The [rs-dpr-service chart](https://github.com/RS-PYTHON/rs-helm/tree/develop/charts/rs-dpr-service) creates the
launcher's namespace-scoped ServiceAccount, Role and RoleBinding. Permissions cover Job creation/deletion and
status, per-run Secret creation/ownership/deletion, Pod listing and Pod logs. Driver Pods do not mount a
Kubernetes ServiceAccount token by default.

For EOPF, a per-run Secret carries the JupyterHub token or local Gateway credentials. The existing S3 Secret is
also referenced by the Pod. The launcher creates the per-run Secret before the Job and adds Job ownership once
the Job UID is known, so Kubernetes can garbage-collect the Secret with the Job. Conversion Jobs receive no
Gateway credentials. Do not put credential values in labels, logs, images or committed payloads.

This does not eliminate all Dask-side credential transmission: tasktable setup forwards environment settings,
and worker storage checks submit storage options. Labels select Jobs for monitoring; they are not an RBAC
authorization boundary.

Operators must provide node capacity, required storage mounts, image-pull credentials and network access to
Gateway, the scheduler, S3 and configured telemetry endpoints. Dedicated driver placement, quotas, LimitRanges
and monitoring dashboards are **deployment choices**, not automatically provisioned by this architecture.

## Status, logs and cancellation

The OGC job is marked `running` during submission, **including while the Pod is Pending**. Pod `Running` is a
Kubernetes phase, not proof that EOPF has started or that the Pod is ready. `run_processor` in Prefect still covers
submission, waiting and execution; no separate Prefect provisioning task is created.

The service logs Job creation, the first observed Pod phase and its transition to `Running` when observed.
Short Jobs can finish between polls. It follows Pod output and forwards it to the existing SSE endpoint.
The complete `Python package versions:` list is grouped into one log entry (bounded to 1 MiB); this is not a
general-purpose multiline log parser.

The Kubernetes log stream also uses the 30-second read timeout: a silent Pod can produce `Read timed out`
warnings without failing. Interrupted reads are retried with a backoff of 1, 2, 5, 10, then 30 seconds. Timestamp-based
resumption suppresses already-read output, but it is **best effort**, not a durable exactly-once log transport:
rotation and timestamp-boundary cases can lose output. A normal stream end or HTTP 400/404 ends the relay.
Job-status polling is independent: a log-stream problem does not itself fail a processor.

A completed Job yields `successful`; Job failure or recognised fatal startup errors yield `failed`, with
container diagnostics, including `OOMKilled`. This describes runner execution, not later Prefect steps.

`DELETE /dpr/jobs/{job_id}` requests **background** Job deletion and removes the OGC record. The runner forwards
SIGTERM to its subprocess; Kubernetes can ultimately use SIGKILL after the grace period, without final report
upload. Cancellation does not roll back products already written or delete the user's Gateway cluster.
See [Cancel a DPR run](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/docs/doc/cancel-dpr-run.md).

## Local mode and debugging

The [local mode guide](https://github.com/RS-PYTHON/rs-demo/blob/develop/docs/local-mode.md) is the operational
reference for Docker Compose, image imports and source overrides.

```mermaid
flowchart TB
    subgraph compose["Docker Compose network"]
        flow["Jupyter / Prefect flows"] --> service["rs-dpr-service"]
        service -- "Kubernetes API and mounted ServiceAccount files" --> k3s["Privileged k3s container: runner Jobs only"]
        init["k3s-init: RBAC, token files and S3 Secret setup"] --> k3s
        dask["dask-* containers: local Gateway + scheduler / workers"]
        s3["SeaweedFS S3"]
        k3s -- "EOPF tasks via hostNetwork and Docker DNS" --> dask
        k3s <-->|"Configuration, products, reports"| s3
    end
    docker["Docker image store"] -- "k3s/import-image.sh" --> containerd["k3s containerd image store"]
    containerd --> k3s
```

k3s runs only the runner Jobs; Dask clusters, Prefect, S3 and the service remain in Compose. The same
`ProcessingJobLauncher` is used in both deployment modes. Locally, ServiceAccount files exported by `k3s-init`
let the service use Kubernetes in-cluster client configuration.

The local template uses `hostNetwork: true` and `dnsPolicy: Default` to reach Compose service names through
Docker DNS. Its shared memory request/limit is **4Gi**, not the cluster default of 16Gi. Local RBAC mirrors the
chart; no ResourceQuota or LimitRange is configured.

Docker and k3s containerd have **separate image stores**. Import the selected processor image with
`bash k3s/import-image.sh <compose-service>` from `rs-demo/local-mode`. `IfNotPresent` permits use of imported
images. Reimport after an image change or deletion of the k3s data volume (`docker compose down -v`).
The privileged k3s container is intended for a trusted development/CI environment.

For IDE breakpoints, use the existing processor image and mount its source checkout, then run EOPF directly
with a single-process `LocalCluster`: [Debug a processor locally](debug-processor.md).
No combined processor/service `localcluster` image or inline service execution is needed.
Separately, the experimental API `local_cluster` configuration runs its scheduler/workers **inside the Job**;
it is not the normal Compose-to-Gateway path.

## Implementation status and remaining work

| Area | Current limitation |
|---|---|
| Service restart | Status records are stored in PostgreSQL, but the per-run monitor and log buffer are in-process. Restarting the service does not resume monitoring existing Jobs. |
| Submission | Deterministic Job names are not a complete idempotent retry protocol. An ambiguous create/owner-patch failure triggers best-effort Job/Secret deletion; inspect resources before retrying. |
| Pending Jobs | No default startup timeout or execution deadline. Unschedulable Pods and quota/admission failures preventing Pod creation can wait indefinitely; Kubernetes events are not collected by the monitor. |
| Cancellation | Kubernetes deletion errors are logged, but the OGC record is still removed. Cancellation before creation and concurrent completion are not a durable coordinated protocol. |
| Retries and side effects | `backoffLimit: 0` avoids ordinary Job failure retries, but Kubernetes may replace a Pod after node loss. Outputs are not transactional; inspect existing data before any manual retry. |
| Compatibility | Dynamic tasktables still require a compatible service-side Dask client. Image tags must be immutable for reliable driver/worker version alignment. |
| Resources | Shared defaults and explicit processor overrides are supported, but no automatic sizing, quotas or dedicated node pool. Measure full-size workloads and temporary disk. |
| Observability | Log relay is best effort. EOPF receives linked trace context; conversion receives trace environment settings but does not initialise a linked runner span. |

## Why this architecture

Previously, rs-dpr-service submitted `ProcessorCaller.run_processor` as a long-running Dask worker task. That
task started EOPF, which then submitted computation to the same cluster. `secede()` released the launcher's
worker thread to avoid starvation, but its subprocess still shared the worker Pod's RAM/CPU. Worker loss could
also replay the whole launcher task and its side effects. SAFE conversion similarly ran as a worker subprocess,
even though its computation used a local threaded scheduler.

The original analysis selected **solution D: one Kubernetes Job per execution**, using the cluster image.
It preserves the processor environment while giving the driver an independent resource budget and an explicit
Kubernetes lifecycle. Running drivers in the API Pod was rejected because their memory and CPU needs would
compete with the REST service and other runs. A Prefect-native launcher would require a wider orchestration
change; it is not part of this implementation.

The earlier options, migration stages and assumptions are no longer an implementation plan. The remaining
limitations above are deliberately separate from the features actually delivered.

## Related pages

- [System architecture](architecture.md)
- [Dask](../services/virtual-environment/dask.md)
- [DPR processors and runner contract](https://github.com/RS-PYTHON/rs-dpr-service/blob/develop/docs/doc/index.md)
- [Dask images and runner packaging](https://github.com/RS-PYTHON/rs-workflow-env/blob/develop/docs/dask_images.md)
- [Add and delete Dask clusters](https://github.com/RS-PYTHON/rs-workflow-env/blob/develop/docs/dask-clusters.md)
- [Local mode](https://github.com/RS-PYTHON/rs-demo/blob/develop/docs/local-mode.md)
- [Debug a processor locally](debug-processor.md)
