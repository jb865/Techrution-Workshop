"""Launch the local portal and open the browser only after it is ready."""
import json
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = 'http://127.0.0.1:8000'
TARGET = BASE + ('/admin' if '--admin' in sys.argv else '/')

def ready():
    try:
        with urllib.request.urlopen(BASE + '/health', timeout=0.5) as response:
            return json.load(response) == {'service':'techrution-workshops','status':'ready'}
    except (OSError, ValueError):
        return False

if __name__ == '__main__':
    if ready():
        print('Portal already running. Opening:', TARGET)
        webbrowser.open(TARGET)
        sys.exit(0)
    print('Starting Techrution portal. Keep this window open.', flush=True)
    process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', '8000'], cwd=ROOT)
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                print('Server could not start. See the error above. Check whether port 8000 is occupied.')
                sys.exit(1)
            if ready():
                print('Portal ready:', TARGET, flush=True)
                webbrowser.open(TARGET)
                sys.exit(process.wait())
            time.sleep(.25)
        print('Server did not become ready. See errors above.')
        sys.exit(1)
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
