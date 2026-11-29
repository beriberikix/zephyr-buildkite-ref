#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Install as $ZCI_HOME/hil/power-cycle.sh (default ~/.zephyr-ci/hil/). Example: cut USB power to the board's hub port.
# $ZCI_HOME/hil/ports.env maps each agent_board to its uhubctl hub location and port:
#   nrf52840dk_hub=1-1.2
#   nrf52840dk_port=3
set -euo pipefail

board="$1"
source "${ZCI_HOME:-$HOME/.zephyr-ci}/hil/ports.env"

hub_var="${board}_hub"
port_var="${board}_port"

uhubctl -l "${!hub_var}" -p "${!port_var}" -a cycle -d 2
sleep 3   # let the probe and serial port re-enumerate
