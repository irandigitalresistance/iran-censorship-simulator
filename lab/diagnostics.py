"""Run the dashboard's feedback recording from the local terminal."""

import http.client
import json
import os
import shutil
import sys
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

from .store import RUN_KEY


@contextmanager
def request(port, path, *, start=False):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        if start:
            connection.request("POST", path, b"{}", {"Content-Type": "application/json"})
        else:
            connection.request("GET", path)
        response = connection.getresponse()
        if response.status >= 300:
            message = json.load(response).get("error")
            raise ValueError(message or f"The lab returned HTTP {response.status}.")
        yield response
    finally:
        connection.close()


def wait_for_recording(port, run):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        with request(port, "/api/status") as response:
            active = json.load(response)["state"]["run"]
        if active != run:
            with request(port, f"/api/runs/{run}/manifest") as response:
                record = json.load(response)["run"]
            if record["status"] != "complete":
                raise ValueError(record.get("note") or "The feedback recording ended early.")
            return
        time.sleep(.5)
    raise ValueError("Timed out waiting for the recording. Check Saved experiments on the dashboard.")


def save_archive(response, destination):
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            shutil.copyfileobj(response, stream, 64 * 1024)
        with zipfile.ZipFile(destination) as archive:
            expected = {"manifest.json", "summary.json", "events.jsonl"}
            if not expected.issubset(archive.namelist()) or archive.testzip() is not None:
                raise ValueError("The downloaded feedback ZIP did not pass its integrity check.")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def run(port, output):
    try:
        if output and (output.exists() or not output.parent.is_dir()):
            raise ValueError("Choose a new ZIP filename in an existing directory.")
        with request(port, "/api/diagnostics", start=True) as response:
            run_id = json.load(response).get("run", "")
        if not isinstance(run_id, str) or not RUN_KEY.fullmatch(run_id):
            raise ValueError("The lab returned an invalid recording identifier.")
        print(f"Recording feedback {run_id} from the three lab destinations…", flush=True)
        wait_for_recording(port, run_id)
        destination = output or Path(f"filtering-feedback-{run_id}.zip")
        with request(port, f"/api/runs/{run_id}/export") as response:
            save_archive(response, destination)
    except (OSError, ValueError, http.client.HTTPException, zipfile.BadZipFile) as error:
        print(f"Feedback recording: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    print(f"Saved {destination}")
    return 0
