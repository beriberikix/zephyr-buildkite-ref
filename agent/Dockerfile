# Optional: extend the upstream Zephyr CI image. Point .buildkite/ci-image at the result.
# Match CI_TAG to the Zephyr revision in west.yml.
ARG CI_TAG=v0.27.4
FROM ghcr.io/zephyrproject-rtos/ci:${CI_TAG}

RUN apt-get update \
 && apt-get install -y --no-install-recommends jq usbutils \
 && rm -rf /var/lib/apt/lists/*

# Vendor flash tools that can't be redistributed (SEGGER J-Link, for example) are either
# bind-mounted from the host via the docker plugin's `volumes`, or added in a private layer.
