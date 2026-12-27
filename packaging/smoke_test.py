"""Start a built desktop executable, check that it serves pages and signs in, then close it from the page.

usage: python packaging/smoke_test.py dist/myGenTree[.exe]
"""

import http.cookiejar
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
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
            browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            with browser.open(url, timeout=10) as resp:
                page = resp.read().decode("utf-8")
                assert resp.status == 200 and "csrf_token" in page, "desktop login did not reach the app"
            print("desktop login: ok")
            form = re.search(r'action="/quit"[^>]*>\s*<input type="hidden" name="csrf_token" value="([^"]+)"', page)
            assert form, "no Close button on the page"
            with browser.open("http://127.0.0.1:18765/quit", urllib.parse.urlencode({"csrf_token": form.group(1)}).encode(),
                              timeout=10) as resp:
                assert resp.status == 200
            assert proc.wait(timeout=30) == 0 and not instance.exists(), "Close did not stop the app cleanly"
            print("close from the browser: ok")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=30)


if __name__ == "__main__":
    main(sys.argv[1])
