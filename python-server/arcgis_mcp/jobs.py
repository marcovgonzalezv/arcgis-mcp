"""Long-running geoprocessing job coordinator with MCP progress heartbeats.

A job command (such as run_gp_tool) blocks on the Named Pipe in a background
worker thread while the asyncio/anyio event loop stays responsive, polls
job_status over a concurrent pipe connection, and emits MCP progress
notifications every few seconds. If the MCP client cancels the call, cancel_job
is dispatched automatically to ArcGIS Pro so the operation stops cleanly.

Some MCP desktop clients enforce a fixed per-call timeout (~60 s) regardless of
progress notifications. Setting ARCGIS_MCP_MAX_WAIT_S below that limit makes a
long call return early with the job still running in ArcGIS Pro; job_result can
then wait for completion across subsequent calls.
"""

import os
import threading
import time
import uuid

import anyio
from mcp.server.mcpserver import Context

from .pipe_client import ArcGisPipeClient

HEARTBEAT_SECONDS = 5.0
POLL_SECONDS = 0.25
MAX_WAIT_S = float(os.environ.get("ARCGIS_MCP_MAX_WAIT_S", "0") or 0)

client = ArcGisPipeClient()

# In-flight jobs started by this server process:
# job_id -> {"command": str, "params": dict, "result": dict | None}
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def new_job_id() -> str:
    return uuid.uuid4().hex[:12]


async def send(
    command: str,
    params: dict | None = None,
    timeout_ms: int = 5000,
    retries: int | None = None,
) -> dict:
    """Runs a short IPC command in a worker thread without blocking the event loop."""
    return await anyio.to_thread.run_sync(
        lambda: client.send_command(
            command, params or {}, timeout_ms=timeout_ms, retries=retries
        )
    )


async def cancel(job_id: str | None = None) -> dict:
    payload = {"job_id": job_id} if job_id else {}
    return await send("cancel_job", payload, timeout_ms=3000, retries=1)


def job_meta(job_id: str) -> dict | None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        return {"command": job["command"], "params": dict(job["params"])}


def _start(command: str, params: dict) -> str:
    job_id = new_job_id()
    wire_params = {**params, "job_id": job_id}
    with _jobs_lock:
        _jobs[job_id] = {"command": command, "params": dict(params), "result": None}

    def work() -> None:
        result = client.send_command(command, wire_params, retries=0)
        with _jobs_lock:
            if job_id in _jobs:
                _jobs[job_id]["result"] = result

    threading.Thread(target=work, name=f"arcgis-mcp-job-{job_id}", daemon=True).start()
    return job_id


async def run_job(command: str, params: dict, ctx: Context | None = None) -> dict:
    """Starts a tracked job command and awaits completion while reporting progress."""
    job_id = _start(command, params)
    return await wait(job_id, ctx)


async def wait(
    job_id: str, ctx: Context | None = None, max_wait: float | None = None
) -> dict:
    """Waits for an active job, returning early with running=True if max_wait expires."""
    effective_max_wait = MAX_WAIT_S if max_wait is None else max_wait
    started = time.monotonic()
    next_beat = started + HEARTBEAT_SECONDS

    try:
        while True:
            with _jobs_lock:
                job = _jobs.get(job_id)
                if job is None:
                    return {
                        "success": False,
                        "error_code": "UNKNOWN_JOB",
                        "message": (
                            f"No job '{job_id}' was started by this server, "
                            "or its result was already returned."
                        ),
                    }
                if job["result"] is not None:
                    del _jobs[job_id]
                    result = job["result"]
                    result.setdefault("data", None)
                    return result

            now = time.monotonic()
            if effective_max_wait and now - started >= effective_max_wait:
                snapshot = await _job_snapshot(job_id)
                return {
                    "success": True,
                    "running": True,
                    "data": {
                        "job_id": job_id,
                        "running": True,
                        "progress": snapshot,
                        "next_step": (
                            f"Call job_result(job_id='{job_id}') to keep waiting, "
                            f"or cancel_job(job_id='{job_id}') to stop it."
                        ),
                    },
                }
            if now >= next_beat:
                await _heartbeat(ctx, job_id, now - started)
                next_beat = now + HEARTBEAT_SECONDS
            await anyio.sleep(POLL_SECONDS)
    except BaseException:
        with _jobs_lock:
            unfinished = job_id in _jobs and _jobs[job_id]["result"] is None
        if unfinished:
            with anyio.CancelScope(shield=True):
                await cancel(job_id)
        raise


async def _job_snapshot(job_id: str) -> dict:
    resp = await send("job_status", timeout_ms=1000, retries=0)
    running = (resp.get("data") or {}).get("running_job") or {}
    return running if running.get("job_id") == job_id else {}


async def _heartbeat(ctx: Context | None, job_id: str, elapsed: float) -> None:
    if ctx is None:
        return

    message = f"{elapsed:.0f} s elapsed"
    snapshot = await _job_snapshot(job_id)
    if snapshot.get("percent") is not None:
        message += f", {snapshot['percent']}%"
    if snapshot.get("last_message"):
        message += f": {snapshot['last_message'][:200]}"

    await ctx.report_progress(progress=float(round(elapsed)), message=message)
