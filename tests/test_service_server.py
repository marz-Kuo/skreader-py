"""Exercise Uvicorn's real port-binding failure and lifespan cleanup."""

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
        from unittest.mock import MagicMock
        import uvicorn
        from skreader.service.app import create_app
        from skreader.service.manager import DeviceManager
        from tests.test_service_codec import CONTEXT

        class ObservedManager(DeviceManager):
            def stop(self):
                super().stop()
                Path(sys.argv[1]).write_text(json.dumps(self.status()))

        instrument = MagicMock()
        instrument.connect.return_value = {}
        instrument.poll.return_value = CONTEXT.info
        manager = ObservedManager(lambda: instrument)
        uvicorn.run(create_app(manager), host="127.0.0.1", port=int(sys.argv[2]))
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
    assert status["state"] == "stopped"
    assert status["connected"] is False
    assert status["workerAlive"] is False
