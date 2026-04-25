import glob
import os
import shutil
import subprocess


FILES = (
    ("main.py", ":main.py"),
    ("Roboto-Medium.af", ":Roboto-Medium.af"),
)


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

for src, dest in FILES:
    subprocess.run([MPREMOTE, "connect", PORT, "cp", src, dest], check=True)

subprocess.run([MPREMOTE, "connect", PORT, "reset"], check=True)
print("Deployed Presto Conway to", PORT)
