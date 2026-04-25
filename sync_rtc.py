import datetime
import glob
import os
import shutil
import subprocess
import time


def mpremote_cmd():
    return os.environ.get("MPREMOTE") or shutil.which("mpremote") or "mpremote"


def detect_port():
    env_port = os.environ.get("PRESTO_PORT")
    if env_port:
        return env_port

    candidates = sorted(glob.glob("/dev/cu.usbmodem*") + glob.glob("/dev/ttyACM*"))
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise SystemExit("No Presto serial port found. Set PRESTO_PORT=/path/to/port.")

    ports = "\n".join("  " + port for port in candidates)
    raise SystemExit("Multiple serial ports found. Set PRESTO_PORT to one of:\n" + ports)


MPREMOTE = mpremote_cmd()
PORT = detect_port()

if not os.path.exists(MPREMOTE) and shutil.which(MPREMOTE) is None:
    raise SystemExit("mpremote not found. Install it or set MPREMOTE=/path/to/mpremote.")


def mpremote_exec(code):
    subprocess.run([MPREMOTE, "connect", PORT, "exec", code], check=True)


now = datetime.datetime.now().astimezone()
utc_offset = int(now.utcoffset().total_seconds())
local_epoch = int(time.time()) + utc_offset
rtc_tuple = (
    now.year,
    now.month,
    now.day,
    now.weekday(),
    now.hour,
    now.minute,
    now.second,
    0,
)

mpremote_exec("import machine; machine.RTC().datetime({})".format(rtc_tuple))
mpremote_exec("open('/time_offset.txt', 'w').write('{}')".format(local_epoch))
mpremote_exec("open('/tz_offset.txt', 'w').write('{}')".format(utc_offset))
mpremote_exec("open('/time_arm.txt', 'w').write('1')")

print("Synced Presto RTC on", PORT, "to", now.strftime("%Y-%m-%d %I:%M:%S %p %Z"))
