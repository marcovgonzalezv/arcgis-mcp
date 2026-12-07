import importlib
import pathlib
import sys
import threading
import time
import unittest

import anyio

PYTHON_SERVER = pathlib.Path(__file__).resolve().parents[1]
if str(PYTHON_SERVER) not in sys.path:
    sys.path.insert(0, str(PYTHON_SERVER))

pipe_client = importlib.import_module("arcgis_mcp.pipe_client")


class FakePipeClient:
    """Simulates ArcGIS Pro Add-In responses for long-running GP jobs and status."""

    def __init__(self, run_seconds: float = 0.4, final_cancelled: bool = False):
        self.run_seconds = run_seconds
        self.final_cancelled = final_cancelled
        self.calls: list[str] = []
        self.cancelled = threading.Event()
        self.job_id: str | None = None

    def send_command(self, command, params=None, timeout_ms=None, retries=None):
        params = params or {}
        self.calls.append(command)
        if command == "run_gp_tool":
            self.job_id = params.get("job_id", "job123456789")
            deadline = time.monotonic() + self.run_seconds
            while time.monotonic() < deadline:
                if self.cancelled.is_set():
                    return {
                        "success": True,
                        "data": {
                            "tool_name": params.get("tool_name", "Buffer_analysis"),
                            "job_id": self.job_id,
                            "success": False,
                            "cancelled": True,
                            "messages": ["[Warning] Cancelled by user."],
                            "outputs": [],
                        },
                    }
                time.sleep(0.02)
            return {
                "success": True,
                "data": {
                    "tool_name": params.get("tool_name", "Buffer_analysis"),
                    "job_id": self.job_id,
                    "success": not self.final_cancelled,
                    "cancelled": self.final_cancelled,
                    "messages": ["[Message] Buffer complete."],
                    "outputs": [r"C:\Temp\out.gdb\Roads_Buffer"],
                },
            }
        if command == "job_status":
            job = {
                "job_id": self.job_id,
                "kind": "run_gp_tool:Buffer_analysis",
                "elapsed_s": 1.2,
                "percent": 45,
                "last_message": "Buffering features...",
                "cancel_requested": self.cancelled.is_set(),
            }
            return {"success": True, "data": {"running_job": job}}
        if command == "cancel_job":
            self.cancelled.set()
            return {
                "success": True,
                "data": {
                    "cancelled": True,
                    "job_id": params.get("job_id") or self.job_id,
                    "message": "Cancel requested.",
                },
            }
        if command == "status":
            return {
                "success": True,
                "data": {
                    "mcp_version": "0.7.0",
                    "addin_version": "0.7.0",
                    "arcgis_pro_version": "3.8.1.4371",
                    "running_job": None,
                    "project": {
                        "name": "CityPlan.aprx",
                        "path": r"C:\GIS\CityPlan.aprx",
                        "maps": ["MainMap"],
                        "active_map": "MainMap",
                        "layers": [
                            {
                                "name": "Roads",
                                "type": "FeatureLayer",
                                "visible": True,
                                "parent": None,
                            }
                        ],
                        "tables": ["Permits"],
                    },
                    "project_note": None,
                },
            }
        raise AssertionError(f"Unexpected command: {command}")


class FakeContext:
    def __init__(self):
        self.progress_events: list[tuple[float, float | None, str | None]] = []

    async def report_progress(self, progress, total=None, message=None):
        self.progress_events.append((progress, total, message))


class PipeClientRetrySafetyTest(unittest.TestCase):
    def test_failure_after_send_is_never_retried(self):
        client = pipe_client.ArcGisPipeClient(retries=2, retry_delay_ms=0)
        attempts = []

        def broken_after_write(command, params, timeout_ms):
            attempts.append(command)
            raise OSError("pipe closed before the full response was read")

        client._send_once = broken_after_write
        response = client.send_command("run_gp_tool", {"tool_name": "Buffer_analysis"})

        self.assertFalse(response["success"])
        self.assertEqual(1, len(attempts))

    def test_failure_before_send_is_retried(self):
        self.assertTrue(
            hasattr(pipe_client, "RequestNotSentError"),
            "RequestNotSentError must be defined in pipe_client",
        )
        client = pipe_client.ArcGisPipeClient(retries=2, retry_delay_ms=0)
        attempts = []

        def not_connected(command, params, timeout_ms):
            attempts.append(command)
            raise pipe_client.RequestNotSentError("pipe busy before send")

        client._send_once = not_connected
        response = client.send_command("status")

        self.assertFalse(response["success"])
        self.assertEqual(3, len(attempts))


class JobsAndToolsTest(unittest.TestCase):
    def setUp(self):
        self.jobs = importlib.import_module("arcgis_mcp.jobs")
        self.core_tools = importlib.import_module("arcgis_mcp.tools.core_tools")
        self.gp_tools = importlib.import_module("arcgis_mcp.tools.geoprocessing_tools")
        self._saved = (
            self.jobs.client,
            self.jobs.HEARTBEAT_SECONDS,
            self.jobs.POLL_SECONDS,
            self.jobs.MAX_WAIT_S,
        )
        self.jobs.HEARTBEAT_SECONDS = 0.08
        self.jobs.POLL_SECONDS = 0.02
        self.jobs.MAX_WAIT_S = 0.0

    def tearDown(self):
        (
            self.jobs.client,
            self.jobs.HEARTBEAT_SECONDS,
            self.jobs.POLL_SECONDS,
            self.jobs.MAX_WAIT_S,
        ) = self._saved

    def test_long_gp_job_reports_mcp_progress_heartbeats(self):
        self.jobs.client = FakePipeClient(run_seconds=0.35)
        ctx = FakeContext()

        result = anyio.run(
            self.jobs.run_job,
            "run_gp_tool",
            {
                "tool_name": "Buffer_analysis",
                "parameters": ["Roads", "Out", "10 Meters"],
            },
            ctx,
        )

        self.assertTrue(result["success"])
        self.assertFalse(result["data"]["cancelled"])
        self.assertGreaterEqual(len(ctx.progress_events), 2)
        self.assertIn("45%: Buffering features...", ctx.progress_events[-1][2])
        self.assertNotIn("cancel_job", self.jobs.client.calls)

    def test_client_cancellation_sends_cancel_job_to_pro(self):
        self.jobs.client = FakePipeClient(run_seconds=5.0)

        async def cancel_mid_flight():
            with anyio.move_on_after(0.15):
                await self.jobs.run_job(
                    "run_gp_tool",
                    {"tool_name": "Buffer_analysis", "parameters": []},
                    None,
                )

        anyio.run(cancel_mid_flight)

        self.assertIn("cancel_job", self.jobs.client.calls)
        self.assertTrue(self.jobs.client.cancelled.wait(1.0))

    def test_max_wait_returns_running_then_job_result_finishes(self):
        self.jobs.client = FakePipeClient(run_seconds=0.45)
        self.jobs.MAX_WAIT_S = 0.12

        async def flow():
            first_text = await self.gp_tools.run_gp_tool_async(
                "Buffer_analysis", ["Roads", "Out", "10 Meters"]
            )
            # Extract job_id from active jobs or response
            job_id = self.jobs.client.job_id
            self.jobs.MAX_WAIT_S = 5.0
            second_text = await self.gp_tools.job_result(job_id)
            third_text = await self.gp_tools.job_result(job_id)
            return first_text, second_text, third_text

        first_text, second_text, third_text = anyio.run(flow)

        self.assertIn("still running", first_text.lower())
        self.assertIn("job_result", first_text)
        self.assertIn("executed successfully", second_text)
        self.assertIn("Buffer complete", second_text)
        self.assertIn("UNKNOWN_JOB", third_text)
        self.assertNotIn("cancel_job", self.jobs.client.calls)

    def test_run_gp_tool_async_enforces_destructive_guard_and_formats_cancellation(
        self,
    ):
        blocked = anyio.run(
            self.gp_tools.run_gp_tool_async,
            "Delete_management",
            ["Roads"],
        )
        self.assertIn("allow_delete", blocked)

        self.jobs.client = FakePipeClient(run_seconds=0.05, final_cancelled=True)
        cancelled_text = anyio.run(
            self.gp_tools.run_gp_tool_async,
            "Buffer_analysis",
            ["Roads", "Out", "10 Meters"],
        )
        self.assertIn("cancelled", cancelled_text.lower())

    def test_status_and_cancel_job_tools(self):
        self.jobs.client = FakePipeClient(run_seconds=0.05)

        status_text = anyio.run(self.core_tools.status)
        self.assertIn("CityPlan.aprx", status_text)
        self.assertIn("MainMap", status_text)
        self.assertIn("Roads", status_text)

        cancel_text = anyio.run(self.gp_tools.cancel_job, "job123")
        self.assertIn("Cancel requested", cancel_text)

        # Simulate offline ArcGIS Pro
        class OfflineClient:
            def send_command(self, command, params=None, timeout_ms=None, retries=None):
                return {
                    "success": False,
                    "error_code": "IPC_UNAVAILABLE",
                    "message": "pipe timed out",
                }

        self.jobs.client = OfflineClient()
        offline_text = anyio.run(self.core_tools.status)
        self.assertIn("PRO_NOT_RUNNING", offline_text)


if __name__ == "__main__":
    unittest.main()
