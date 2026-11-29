#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""twister serial_pty for boards flashed over their own UART (Espressif).

twister runs this with a pty as stdin/stdout and treats it as the board's serial
port. Use it with `flash_before: true` in the hardware map. twister then flashes
first, with nothing else reading the port, and only then starts this script. The
script opens the port, resets the board through the auto-reset circuit
(RTS -> EN, with DTR -> IO9 kept high) and relays the console.

Why: if twister holds the port while esptool flashes, it eats the ROM loader's
replies ("Failed to start stub flasher. Unexpected response: b'HAI'"). Opening the
port only after flashing would race the post-flash reset and miss the boot
output; resetting here captures it from the start.

The port is any pyserial URL:
  /dev/hil/esp32c6/serial                              (Linux host, passthrough)
  rfc2217://host.docker.internal:2217?ign_set_control  (agent/hil-serial-bridge)

usage: reset-console.py <port-or-url> [baud]
"""
import os
import selectors
import sys
import time

import serial

url = sys.argv[1]
baud = int(sys.argv[2]) if len(sys.argv) > 2 else 115200

# The flasher may still be closing the port (an RFC2217 bridge serves one client).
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
    sys.stderr.write(f"reset-console: cannot open {url}\n")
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
