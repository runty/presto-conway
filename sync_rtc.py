import datetime
import subprocess
import time


PORT = "/dev/cu.usbmodem83101"
MPREMOTE = "/Users/phobus/.local/bin/mpremote"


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

code = "import machine; machine.RTC().datetime({})".format(rtc_tuple)
subprocess.run([MPREMOTE, "connect", PORT, "exec", code], check=True)
subprocess.run(
    [MPREMOTE, "connect", PORT, "exec", "open('/time_offset.txt', 'w').write('{}')".format(local_epoch)],
    check=True,
)
subprocess.run(
    [MPREMOTE, "connect", PORT, "exec", "open('/tz_offset.txt', 'w').write('{}')".format(utc_offset)],
    check=True,
)
subprocess.run(
    [MPREMOTE, "connect", PORT, "exec", "open('/time_arm.txt', 'w').write('1')"],
    check=True,
)
print("Synced Presto RTC to", now.strftime("%Y-%m-%d %I:%M:%S %p %Z"))
