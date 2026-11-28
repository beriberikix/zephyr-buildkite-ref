#!/usr/bin/env python3
"""twister serial_pty for a board behind an RFC2217 bridge (agent/hil-serial-bridge).

twister runs this with a pty as stdin/stdout and treats it as the board's serial
port. Used with `flash_before: true` in the hardware map: twister flashes first
(esptool holds the single RFC2217 connection), then starts this script, which
connects, resets the board through the auto-reset circuit (RTS -> EN, DTR -> IO0/9
kept high) and relays the console. The reset means the boot output is captured
from the start instead of racing the post-flash reset.

usage: rfc2217-console.py rfc2217://host.docker.internal:2217 [baud]
"""
import os
import selectors
import sys
import time

import serial

url = sys.argv[1]
baud = int(sys.argv[2]) if len(sys.argv) > 2 else 115200

# The flasher may still be closing its connection; the server accepts one at a time.
for attempt in range(50):
    try:
        ser = serial.serial_for_url(url, baudrate=baud, timeout=0, do_not_open=True)
        ser.dtr = False   # IO9 high: normal boot, not download mode
        ser.rts = False
        ser.open()
        break
    except (serial.SerialException, OSError):
        time.sleep(0.2)
else:
    sys.stderr.write(f"rfc2217-console: cannot connect to {url}\n")
    sys.exit(1)

ser.reset_input_buffer()   # drop stale bytes before the reset, not after it
ser.rts = True        # EN low
time.sleep(0.1)
ser.rts = False       # EN high: boot

out = sys.stdout.buffer
sel = selectors.DefaultSelector()
sel.register(sys.stdin.fileno(), selectors.EVENT_READ)
while True:
    data = ser.read(4096)
    if data:
        out.write(data)
        out.flush()
    for _key, _ in sel.select(timeout=0.02):
        chunk = os.read(sys.stdin.fileno(), 4096)
        if not chunk:
            sys.exit(0)
        ser.write(chunk)
