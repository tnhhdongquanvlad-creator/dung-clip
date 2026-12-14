import os, sys
os.environ["LANG"] = "en_US.UTF-8"
os.environ["LC_ALL"] = "en_US.UTF-8"
# The bundle starts with stdout/stderr on /dev/null and an ASCII locale: log to a file in UTF-8.
_log = os.path.expanduser("~/Movies/Dựng Clip/.cache/app.log")
os.makedirs(os.path.dirname(_log), exist_ok=True)
_f = open(_log, "a", encoding="utf-8", errors="replace", buffering=1)
sys.stdout = sys.stderr = _f
import datetime
print(f"\n===== start {datetime.datetime.now():%Y-%m-%d %H:%M:%S} =====", flush=True)
from pathlib import Path
# the engine folder = two levels up from this script (works for any user / install folder)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.main import main
main()
