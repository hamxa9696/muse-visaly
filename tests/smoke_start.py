"""Start Visaly on a clean data folder and check that a brand-new user's first pages answer:
set-up, the writer check and the job list. Used by the Windows and Mac checks on GitHub.

python tests/smoke_start.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = os.environ.get("VISALY_PORT", "8799")

# Never through a proxy: a machine (or CI runner) with http_proxy set
# would otherwise send 127.0.0.1 to the proxy and the smoke test would
# fail on a healthy Visaly. An empty ProxyHandler means direct only.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _open(url):
    # The dashboard CSRF header every /api call must carry (a cross-site
    # page cannot set it); without it Visaly rightly refuses with 403.
    request = urllib.request.Request(url, headers={"x-visaly-app": "1"})
    return _OPENER.open(request, timeout=10)


def get(path):
    with _open(f"http://127.0.0.1:{PORT}/api{path}") as reply:
        return json.loads(reply.read().decode("utf-8"))


def main():
    data = tempfile.mkdtemp(prefix="visaly-smoke-")
    env = {**os.environ, "JA_DATA_HOME": data, "VISALY_PORT": PORT, "JA_NO_NOTIFY": "1",
           "PYTHONIOENCODING": "utf-8",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    server = subprocess.Popen([sys.executable, "-m", "ja.web.app"], env=env)
    try:
        for _ in range(60):
            try:
                status = get("/setup")
                break
            except urllib.error.HTTPError:
                raise  # Visaly answered and refused: that is the failure
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit("Visaly did not start within a minute.")
        assert status["step"] == "start", status
        writers = get("/writers")["writers"]
        assert set(writers) == {"codex", "claude", "local"}, writers
        with _open(f"http://127.0.0.1:{PORT}/") as reply:
            page = reply.read().decode("utf-8")
        assert "<div id=\"root\">" in page or "id=\"root\"" in page, page[:200]
        print("Visaly starts on a clean computer: set-up, writers and the page answer.")
    finally:
        server.terminate()
        server.wait(timeout=20)


if __name__ == "__main__":
    main()
