import csv
import io
import json
import threading
import urllib.request

import pytest

from edge import gateway, recorder
from edge.client import Client
from edge.config import Config, EdgeError
from edge.dashboard import build_server
from edge.mock import MockServer


def events():
    recorder.get_recorder().flush()
    return recorder.read_events()


@pytest.mark.parametrize("mode", ["healthy", "no-timings", "http-error", "timeout"])
def test_client_receipts(mode):
    with MockServer(mode=mode) as fake:
        client = Client(Config(fake.url, fake.server.key, timeout=0.1))
        if mode in ("healthy", "no-timings"):
            receipt = client.chat("private test prompt")["receipt"]
            assert receipt["success"]
            assert receipt["execution_mode"] == "SIMULATED"
        else:
            with pytest.raises(EdgeError):
                client.chat("private test prompt")
        (row,) = events()
        assert row["execution_mode"] == "SIMULATED"
        assert row["success"] == (mode in ("healthy", "no-timings"))
        assert row["generation_tokens_per_second"] == (20 if mode == "healthy" else None)
        assert row["error_type"] == {"http-error": "http_error", "timeout": "timeout"}.get(mode)
        assert row["battery_temperature_c"] is None
        assert "private test prompt" not in recorder.log_path().read_text()
        assert fake.server.key not in recorder.log_path().read_text()


def test_gateway_mirrors_once_and_preserves_auth():
    with MockServer() as fake:
        server = gateway.build_server(fake.url)
        thread = gateway.start(server)
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            valid = Client(Config(base, fake.server.key))
            result = valid.chat("private prompt")
            assert result["receipt"]["source"] == "managed_server"
            assert result["receipt"]["execution_mode"] == "SIMULATED"
            assert len(events()) == 1
            invalid = Client(Config(base, "invalid"))
            with pytest.raises(EdgeError, match="401"):
                invalid.chat("private prompt")
            failed = [r for r in events() if not r["success"]]
            assert failed and all(r["http_status"] == 401 for r in failed)
            assert all(r["model_sha256"] is None for r in failed)
        finally:
            gateway.close(server)
            thread.join(2)


def test_phone_metadata_and_absent_battery(monkeypatch):
    values = {"ro.build.version.sdk": "30", "ro.product.model": "RMX2061"}
    monkeypatch.setattr(recorder, "command", lambda args: values.get(args[-1]))
    telemetry = recorder.DeviceTelemetry()
    try:
        telemetry._sample_battery()
        observation = recorder.observe(telemetry.context, "managed_server")
        row = recorder.finish(observation, after=recorder.sample(telemetry, "after"))
        assert row["execution_mode"] == "REAL_DEVICE"
        assert row["device_name"] == "RMX2061"
        assert row["battery_temperature_c"] is None
        assert row["battery_sampled_at"] is None
        assert row["generation_tokens_per_second"] is None
    finally:
        telemetry.close()


def test_export_excludes_unknown_and_mock_and_sanitizes_metadata():
    for mode in ("SIMULATED", None, "REAL_DEVICE", "MAC_LOCAL"):
        observation = recorder.observe({"execution_mode": mode})
        observation.event.update(
            prompt="private prompt",
            response="private response",
            api_key="private key",
            model_name="/Users/name/model.gguf",
        )
        recorder.finish(observation)
    assert len(events()) == 4
    raw = recorder.log_path().read_text()
    assert "private" not in raw and "/Users/name" not in raw
    assert recorder.log_path().stat().st_mode & 0o777 == 0o600
    with MockServer() as fake:
        server = build_server(Config(fake.url, fake.server.key), port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(url + "/api/history") as response:
                assert len(json.load(response)["events"]) == 4
            for kind in ("json", "csv"):
                with urllib.request.urlopen(url + f"/api/evidence.{kind}") as response:
                    assert response.headers["Content-Disposition"] == (
                        f'attachment; filename="edge-evidence.{kind}"'
                    )
                    body = response.read().decode()
                rows = (
                    json.loads(body) if kind == "json" else list(csv.DictReader(io.StringIO(body)))
                )
                assert {r["execution_mode"] for r in rows} == {"REAL_DEVICE", "MAC_LOCAL"}
                assert all(r["model_name"] == "model.gguf" for r in rows)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


def test_recorder_failure_never_breaks_success(monkeypatch):
    def fail(_):
        raise OSError("disk unavailable")

    monkeypatch.setattr(recorder.Recorder, "_append", fail)
    with MockServer() as fake:
        assert Client(Config(fake.url, fake.server.key)).chat("hi")["receipt"]["success"]
    assert events() == []
    assert recorder.get_recorder().write_errors == 1
