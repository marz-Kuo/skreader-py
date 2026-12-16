"""Exercise Uvicorn's real port-binding failure and entry point cleanup."""

import json
import socket
import subprocess
import sys
import textwrap


def test_occupied_port_stops_the_device_worker(tmp_path):
    checkpoint = tmp_path / "shutdown.json"
    script = textwrap.dedent(
        """
        import json
        import sys
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        import main as service
        from skreader import Device
        from skreader.service.manager import DeviceManager
        from tests.device_testing import DEVICE_INFO

        checkpoint = Path(sys.argv[1])

        class ObservedManager(DeviceManager):
            def stop(self):
                super().stop()
                checkpoint.write_text(json.dumps(self.status()))

        instrument = MagicMock(spec=Device)
        instrument.model_name = "C-800"
        instrument.fw_version = 13
        instrument.cmd_get_device_info.return_value = DEVICE_INFO
        manager = ObservedManager()
        port = sys.argv[2]
        with (
            patch("skreader.service.manager.Device", return_value=instrument),
            patch.object(service, "DeviceManager", return_value=manager),
            patch.object(sys, "argv", ["main.py", "--port", port]),
        ):
            service.main()
        """
    )
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        process = subprocess.run(
            [
                sys.executable,
                "-c",
                script,
                str(checkpoint),
                str(occupied.getsockname()[1]),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    assert process.returncode != 0
    assert checkpoint.exists(), process.stderr
    status = json.loads(checkpoint.read_text())
    assert status["connected"] is False
    assert status["workerAlive"] is False
