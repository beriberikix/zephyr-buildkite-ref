#!/usr/bin/env bash
# Install as /etc/zephyr-hil/power-cycle.sh. Example: cut USB power to the board's hub port.
# /etc/zephyr-hil/ports.env maps each agent_board to its uhubctl hub location and port:
#   nrf52840dk_hub=1-1.2
#   nrf52840dk_port=3
set -euo pipefail

board="$1"
source /etc/zephyr-hil/ports.env

hub_var="${board}_hub"
port_var="${board}_port"

uhubctl -l "${!hub_var}" -p "${!port_var}" -a cycle -d 2
sleep 3   # let the probe and serial port re-enumerate
