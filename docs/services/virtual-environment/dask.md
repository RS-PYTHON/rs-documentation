# Dask

[Dask](https://www.dask.org/) is the Python library used by RS-Python for parallel computing. The Dask clusters
are created on the Kubernetes cluster by [Dask Gateway](https://gateway.dask.org/). They run:

- the [staging](../../rs-server/docs/doc/users/staging.md) tasks, that copy the products from the stations into the
  object storage,
- the [DPR processors](../../rs-dpr-service/docs/doc/index.md).

Each Dask cluster is made of a *scheduler* and of one or several *workers*, created from a Docker image that
contains the code to run (e.g. a DPR processor). The images are described in
[Dask images](../../rs-workflow-env/docs/dask_images.md).

The EOPF **driver** runs in a separate Kubernetes Job using the selected cluster's image; it is not a worker task.
SAFE to Zarr conversions also use a Job, but compute locally in that CPM Pod without using Gateway workers.
See [DPR execution: Kubernetes Jobs and Dask](../../developers/dask-processing.md).

## Cluster labels

The flows and services find the Dask cluster to use thanks to its **label**, e.g. `dask-staging` for the staging
cluster, or the `dask_cluster_label` parameter of the [processing flows](../../rs-client-libraries/docs/doc/flows/index.md).
The available clusters are started by the administrators or by the users themselves, see
[Add and delete Dask clusters](../../rs-workflow-env/docs/dask-clusters.md). To list the running clusters from a
notebook:

```python
from dask_gateway import Gateway

gateway = Gateway()  # the address and authentication are configured in JupyterHub
for cluster in gateway.list_clusters():
    print(cluster.name, cluster.status, cluster.options)
```

## Dask dashboard

The [Dask dashboard](https://docs.dask.org/en/latest/dashboard.html) shows the progress of the computations at a
lower level than Prefect: tasks in progress, memory and CPU used by each worker, task stream, logs... The link to
the dashboard of the cluster used by a DPR processor run is written in the logs of the processing flow, e.g.
`https://dash-dask.processing.ops.rs-python.eu/clusters/dask-gateway.<cluster-id>/status`. See the
[Dask dashboard documentation](https://docs.dask.org/en/latest/dashboard.html) for the description of its pages.

!!! warning "Resources"

    Workers and the driver Job have separate CPU and RAM budgets. Dask may restart a worker approaching its
    memory limit; Kubernetes can also OOM-kill a container. A driver OOM is not fixed by increasing worker memory.
    Choose worker resources according to the processor's `resources_min`
    [task table](../../rs-client-libraries/docs/doc/flows/tasktable-payload.md), and size the Job independently.
    The Dask dashboard shows worker memory, not driver Pod memory; use Kubernetes/Grafana for the latter.

More information is available in the [Dask documentation](https://docs.dask.org/) and in the
[Dask Gateway documentation](https://gateway.dask.org/).
