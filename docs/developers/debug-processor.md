# Debug a processor locally

This tutorial runs EOPF and a processor under the VS Code Python debugger, inside an existing processor image.
The processor's Python sources are mounted from your checkout, so changing Python code does not require rebuilding
the image. The REST service, Prefect, Dask Gateway and k3s are not involved in this execution.

It replaces the old debug setup based on a `localcluster` image containing both rs-dpr-service and the processor.
The Dask `LocalCluster` feature is still supported; here it runs in the debugger's process instead of in a Job.
See [DPR execution: Kubernetes Jobs and Dask](dask-processing.md) for the normal execution architecture.

## 1. Prerequisites

- Docker and VS Code, with the **Dev Containers** extension installed on the host.
- A processor image containing EOPF, the processor and `rs_dpr_service.runner.eopf_runner`.
  Use the same Python, Dask, EOPF and processor versions as the execution you are investigating.
- A checkout of that processor's sources, compatible with the versions installed in the image.
- A complete configuration directory: the original, **unmasked** payload and any files it references.
- A small input dataset and disposable output locations. Start with a short run before debugging a full dataset.

Both `local` and `k8s` processor images can be used for this standalone debug container. Their different default
commands do not matter here: we override the command with `sleep infinity`.
If the runner cannot be imported, rebuild the Dask base image and then the processor image; do not install the
full rs-dpr-service wheel into the processor image. See
[Dask images](https://github.com/RS-PYTHON/rs-workflow-env/blob/develop/docs/dask_images.md).

!!! warning "Use temporary configurations and outputs"
    The runner modifies the payload in place and recreates its `reports` directory. Work on a copy, never on your
    reference configuration. EOPF can write directly to S3: disabling the runner's final upload does **not** prevent
    an output product from overwriting its S3 destination. Give every output a dedicated debug prefix or local path.
    Payloads, environment files and logs can contain credentials. Keep them outside Git and do not share raw copies.

## 2. Prepare a private working directory

Run these commands on the **host**, replacing the image tag and the two source paths:

```shell
export PROCESSOR_IMAGE=ghcr.io/rs-python/dask/l0/local:YOUR_TAG
export PROCESSOR_SOURCE=/absolute/path/to/processor-checkout
export CONFIG_SOURCE=/absolute/path/to/reference-configuration
export DEBUG_DIR="$HOME/rspy-debug/l0"
export DEBUG_NETWORK=rspy-network
export DEBUG_MEMORY=8g

umask 077
mkdir -p "$DEBUG_DIR/config" "$DEBUG_DIR/output" "$DEBUG_DIR/.vscode"
cp -aL "$CONFIG_SOURCE"/. "$DEBUG_DIR/config"/
chmod -R go-rwx "$DEBUG_DIR"
```

Use an otherwise empty `DEBUG_DIR` for a new investigation. The example assumes the payload is
`$DEBUG_DIR/config/payload.yaml`; adapt the Python script below if it is in a subdirectory.
Copy all referenced configuration files too; `-L` copies symlink targets rather than leaving links to the originals.
If your reference configuration is in S3, download it first with
your usual authorized tool. A masked Prefect artifact is not a usable replacement.

Edit the **copied** payload before running anything:

- keep the input storage options and credentials required by the processor;
- replace output paths with disposable locations, for example a dedicated S3 prefix;
- for local outputs, use container paths such as `/work/debug/output/product.zarr`, not host paths;
- keep relative paths consistent with the directory containing the payload.

`rspy-network` is the network of the running rs-demo Compose environment. Use it when accessing local SeaweedFS:
its container endpoint is `http://seaweedfs-s3:9000`, not `http://localhost:9100`.
If you only need remote storage, set `DEBUG_NETWORK=bridge`; the complete local deployment is not required.
Inside the debug container, `localhost` refers to that container.

Create `$DEBUG_DIR/debug.env` with your editor:

```dotenv
RSPY_LOCAL_MODE=true
PROCESSOR_NAME=s3l0
PROCESSOR_MODULE=l0
S3_ACCESSKEY=REPLACE_WITH_YOUR_ACCESS_KEY
S3_SECRETKEY=REPLACE_WITH_YOUR_SECRET_KEY
S3_ENDPOINT=http://seaweedfs-s3:9000
S3_REGION=REPLACE_WITH_YOUR_REGION
LOCAL_DASK_USERNAME=unused-debug
LOCAL_DASK_PASSWORD=unused-debug
OTEL_SDK_DISABLED=true
```

Set `PROCESSOR_NAME` to the service's normalized name, e.g. `s3l0` or `s1ard`.
`PROCESSOR_MODULE` is the Python package you want to debug, e.g. `l0`; it is not necessarily the service name.
Add any other environment variables referenced by your payload or required by the processor.
The S3 variables configure AWS clients; product-specific storage options still come from the payload.
Docker `--env-file` does not expand `${VARIABLE}` references: put the actual values in this private file.

The `unused-debug` values are not credentials for a server. The preparation helper briefly constructs a Gateway
context, then replaces it with a local context before execution; no Gateway connection is made.
Tracing is disabled for this debug session. This is not a test of the production OpenTelemetry setup.

```shell
chmod 600 "$DEBUG_DIR/debug.env"
```

## 3. Start the debug container and check the imports

On the **host**:

```shell
docker run --detach --init \
  --name dpr-debug \
  --network "$DEBUG_NETWORK" \
  --memory "$DEBUG_MEMORY" \
  --cpus=2 \
  --env-file "$DEBUG_DIR/debug.env" \
  --env PYTHONPATH=/work/processor/src:/work/processor \
  --mount "type=bind,src=$PROCESSOR_SOURCE,dst=/work/processor,readonly" \
  --mount "type=bind,src=$DEBUG_DIR,dst=/work/debug" \
  "$PROCESSOR_IMAGE" sleep infinity

docker exec dpr-debug python -c \
  'from rs_dpr_service.runner.eopf_runner import ProcessorCaller; from eopf.triggering.runner import EORunner; print("Runner and EOPF imports OK")'

docker exec dpr-debug python -c \
  'import importlib, os; module = importlib.import_module(os.environ["PROCESSOR_MODULE"]); print(module.__file__)'
```

The last command must point into `/work/processor`, not into `site-packages`. For namespace packages, inspect a
concrete submodule instead. `PYTHONPATH` covers the usual flat and `src/` layouts; adapt it for other layouts.
The runner is supplied by the image's `.pth` file, not by the mounted processor checkout.

The source mount is read-only in the container. Edit the checkout on the host; changes appear in the container.
Restart the Python debug session after each change so imported modules are reloaded.
If you change dependencies, native extensions or installed package metadata, rebuild the image instead.

The image normally runs as `dask` (UID 1000). Check `docker exec dpr-debug id` and the ownership of your mounts.
That user needs read access to the source and write access to the private debug directory.
If your host UID differs, grant access to that specific container UID using an ACL or adjust ownership of the
temporary debug copy. Do not make credential-bearing files world-readable or change ownership of the source repo.

The example caps container memory at 8 GiB. Increase it if your test requires more, within your machine's capacity.
Prefer reducing the test dataset before increasing resources.

## 4. Prepare the payload and run EOPF in the debugger's process

Create `$DEBUG_DIR/debug_processor.py` on the host with the following contents:

```python
import logging
import os
from pathlib import Path

from eopf.triggering.runner import EORunner
from rs_dpr_service.runner.eopf_runner import ClusterInfo, ProcessorCaller


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    payload = Path("/work/debug/config/payload.yaml")
    caller = ProcessorCaller(
        caller_env=dict(os.environ),
        span_context=None,
        dask_gateway_address="",
        cluster_info=ClusterInfo(
            jupyter_token="",
            dask_gateway_address="",
            cluster_label="debug-local",
            cluster_instance="",
        ),
        processor_name=os.environ["PROCESSOR_NAME"],
        job_id="debug-local",
        data={
            "s3_config_dir": str(payload.parent),
            "payload_subpath": payload.name,
            "s3_report_dir": str(payload.parent / "reports"),
            "experimental_config": {
                "local_cluster": {
                    "enabled": True,
                    "n_workers": 1,
                    "threads_per_worker": 1,
                    "memory_limit": 0,
                },
            },
        },
    )
    caller.copy_caller_env()
    caller.init()
    cluster_config = caller.payload_contents["context_managers"][0]["parameters"]["cluster_config"]
    cluster_config.update(processes=False, dashboard_address=None)
    print(f"Debug process PID: {os.getpid()}")
    EORunner().run(caller.payload_contents)
    caller.finalize(upload_outputs=False)


if __name__ == "__main__":
    main()
```

The preparation uses the runner's existing payload customization, S3 aliases, optional secret files and preflight
validation. It operates on the copied configuration. Then the script calls `EORunner` **directly**, not
`caller.run_processor()` or `caller.trigger()`: those launch EOPF in another process.

`processes=False`, one worker and one thread keep Dask tasks in the same Python process as EOPF, making processor
breakpoints reachable. Dask's per-worker memory limit is disabled for this debug run; the Docker memory limit
still protects the host. This configuration does not reproduce production concurrency or memory management.
The extra `processes` setting is applied **in memory after preparation**: it is not currently a field of
`experimental_config.local_cluster`, and putting it in an API request would not enable this debug mode.
The rewritten payload on disk does not contain this additional in-memory override.

Successful runs leave reports under `/work/debug/config/reports` (or the equivalent payload subdirectory).
On an exception, VS Code shows the failing call stack; the script does not catch the exception or upload reports.
This manual execution creates no OGC job record and does not use the Job cancellation/log-forwarding mechanism.
Its local logs are not filtered by the runner's subprocess-output redaction.

## 5. Attach VS Code and set breakpoints

1. In VS Code on the host, run **Dev Containers: Attach to Running Container...** and select `dpr-debug`.
2. In the attached window, open `/work/debug` as the workspace folder.
3. Install the **Python** and **Python Debugger** extensions **in the container**, if prompted.
4. Select `/usr/local/bin/python` with **Python: Select Interpreter**. Do not create or select a new virtual
   environment: use the dependencies already installed in the processor image.
5. Create `/work/debug/.vscode/launch.json`:

    ```json
    {
      "version": "0.2.0",
      "configurations": [
        {
          "name": "EOPF processor: local debug",
          "type": "debugpy",
          "request": "launch",
          "program": "${workspaceFolder}/debug_processor.py",
          "python": "/usr/local/bin/python",
          "cwd": "${workspaceFolder}/config",
          "console": "integratedTerminal",
          "justMyCode": false
        }
      ]
    }
    ```

6. First place a breakpoint on `EORunner().run(...)` in `debug_processor.py`.
7. Open the processor file through **File: Open File...**, using its path under `/work/processor`, and set a
   breakpoint in the processing unit or chunk-processing function you want to investigate.
8. Select **EOPF processor: local debug** and press **F5**.
9. At the first breakpoint, inspect the local Dask configuration without dumping the full credential-bearing
   payload. Continue with **F5** to reach the processor breakpoint.

At a processor breakpoint, `os.getpid()` should match the PID printed by the script.
VS Code can stop in the Dask worker thread; use the **Call Stack** panel to select it.
Enable the **Raised Exceptions** breakpoint when investigating a failure hidden by later error handling.

No debug port is published. VS Code launches the debugger inside the attached container; do not expose a
debugpy listener on a public interface.

## 6. Troubleshooting, limitations and cleanup

| Symptom | Check |
|---|---|
| Runner import fails | Rebuild the Dask base and derived processor images containing the runner and its shared helpers. Do not install the full REST service to work around this. |
| Breakpoint is hollow or never reached | Verify the imported file is under `/work/processor`, open that file in the attached window, disable `justMyCode`, and restart the debug session. |
| Only the runner is debugged | Use the direct `EORunner` call above. Launching the normal runner module starts EOPF in a subprocess. |
| Chunk-function breakpoint is not reached | Confirm the in-memory Dask configuration has `processes=False`. A processor that launches its own Python subprocesses or native executables requires additional debugger configuration. |
| Configuration or reports cannot be written | Check the default container user's access to the temporary debug copy; the source checkout is intentionally mounted read-only. |
| S3 connection fails | Use a container-reachable endpoint; check the environment and the payload's own storage options independently. `localhost` is not the host or SeaweedFS. |
| Payload is rejected as masked | Use the original payload, not a sanitized Prefect artifact. |
| Unexpected output overwrite | Check all output paths in the copied payload before restarting. Disabling final uploads does not disable direct processor writes. |
| Container exits with code 137 | Check `docker inspect dpr-debug --format '{{.State.OOMKilled}}'` and the memory limit. Debug with a smaller dataset or increase the container limit. |

For a failure specific to distributed execution, return to the normal Gateway/Job configuration after the
single-process investigation. A successful local debug run does not validate production scheduling, cancellation,
tracing, worker restarts or concurrent execution.

When finished, stop the Python session in VS Code, then run on the **host**:

```shell
docker stop dpr-debug
docker rm dpr-debug
```

Keep any reports you need, then delete the private debug copy with your file manager, including `debug.env`,
payload copies and logs. The processor checkout is unchanged. Do not use `docker compose down -v` for this cleanup:
it would remove the local deployment's data volumes, which are unrelated to this debug container.
