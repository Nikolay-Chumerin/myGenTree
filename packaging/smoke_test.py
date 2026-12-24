"""Start a built desktop executable, check that it serves pages and signs in, then stop it.

usage: python packaging/smoke_test.py dist/myGenTree[.exe]
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main(exe):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        env = dict(os.environ, DATA_DIR=data, PORT="18765", MYGENTREE_NO_BROWSER="1")
        proc = subprocess.Popen([exe], env=env)
        try:
            instance = Path(data) / "desktop-instance.json"
            for _ in range(60):
                if instance.is_file():
                    break
                if proc.poll() is not None:
                    sys.exit(f"executable exited with code {proc.returncode}")
                time.sleep(1)
            else:
                sys.exit("executable did not start within 60 s")
            url = json.loads(instance.read_text(encoding="utf-8"))["url"]
            with urllib.request.urlopen("http://127.0.0.1:18765/healthz", timeout=10) as resp:
                print("healthz:", json.load(resp))
            with urllib.request.urlopen(url, timeout=10) as resp:
                page = resp.read().decode("utf-8")
                assert resp.status == 200 and "csrf_token" in page, "desktop login did not reach the app"
            print("desktop login: ok")
        finally:
            proc.terminate()
            proc.wait(timeout=30)


if __name__ == "__main__":
    main(sys.argv[1])
