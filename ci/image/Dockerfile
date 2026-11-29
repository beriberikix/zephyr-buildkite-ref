# syntax=docker/dockerfile:1.7
#
# CI image for this app: only what the pipeline uses, for amd64 and arm64.
#
#   base     embeddedcontainers/zephyr base (Debian trixie-slim, west, minimal SDK 1.0.1)
#            https://github.com/embeddedcontainers/zephyr, pinned by index digest
#   + SDK    arm-zephyr-eabi (boards, qemu_cortex_m3), x86_64-zephyr-elf (qemu_x86),
#            riscv64-zephyr-elf (esp32c6_devkitc),
#            host tools pruned to the QEMU systems we run (QEMU_KEEP)
#   + host   gcc/make for native_sim/native/64, ccache 4.14 (upstream binary; see below)
#   + python Zephyr v4.5.0 build and twister requirements (requirements.txt), pinned
#            by constraints.txt; esptool and pyocd for HIL flashing
#   + packs  CMSIS device packs for pyocd (frdm_mcxa153)
#
# Build:  ci/image/build.sh            (tag comes from .buildkite/ci-image)
#
# Runs as any UID: the docker plugin uses propagate-uid-gid, so HOME and the volume
# mountpoints are world-writable (sticky) instead of belonging to a fixed user.

ARG BASE_IMAGE=ghcr.io/embeddedcontainers/zephyr:base-1.0.1SDK@sha256:b0d5a4ae095849a559d7218c64c24c3441cf8c07d4b8e6fa9f7b0d058a2d38c9
FROM ${BASE_IMAGE}

ARG ZEPHYR_SDK_VERSION=1.0.1
ARG ZEPHYR_SDK_TOOLCHAINS="-t arm-zephyr-eabi -t x86_64-zephyr-elf -t riscv64-zephyr-elf"
ENV ZEPHYR_SDK_INSTALL_DIR=/opt/toolchains/zephyr-sdk-${ZEPHYR_SDK_VERSION} \
    ZEPHYR_TOOLCHAIN_VARIANT=zephyr

# QEMU system emulators to keep from the SDK host tools (the rest is ~190 MB).
ARG QEMU_KEEP="qemu-system-i386 qemu-system-x86_64 qemu-system-arm"

# Host packages. wget/xz are needed by setup.sh to fetch toolchains and are removed after.
# Pruning happens in the same layer, otherwise it saves nothing.
# openocd: Debian's build links the system libjaylink (0.4.0 in trixie). The SDK's
# OpenOCD bundles libjaylink 0.3.1, which predates J-Link USB PID 0x1024 (the J-Link
# OB on current nRF DKs) and reports "No J-Link device found". HIL hardware maps
# select it with --openocd=/usr/bin/openocd; SEGGER's own J-Link software is not needed.
COPY --chmod=0755 prune-hosttools.sh /tmp/
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    apt-get -y update \
 && apt-get -y install --no-install-recommends \
      file gcc libc6-dev make openocd util-linux xz-utils wget \
 && ${ZEPHYR_SDK_INSTALL_DIR}/setup.sh -c -h ${ZEPHYR_SDK_TOOLCHAINS} \
 && /tmp/prune-hosttools.sh "${ZEPHYR_SDK_INSTALL_DIR}/hosttools" ${QEMU_KEEP} \
 && apt-get -y remove --purge wget \
 && apt-get -y autoremove

# ccache: Zephyr >= 4.5 ignores ccache < 4.12 (it mishandles -specs, ccache#1625),
# and Debian trixie ships 4.11, so builds silently ran uncached. Use the upstream
# glibc build. Hashes are pinned on first download; signatures are not checked.
ARG CCACHE_VERSION=4.14.3
ARG TARGETARCH
ADD --checksum=sha256:3feb3109f81d0dd856b48c921eb83a6bed716f53e587c2511bc827bf34d8707c \
    https://github.com/ccache/ccache/releases/download/v${CCACHE_VERSION}/ccache-${CCACHE_VERSION}-linux-aarch64-glibc.tar.xz /tmp/ccache-arm64.tar.xz
ADD --checksum=sha256:c94a5688546883eee4c87764b34fa2eb18a4879421a51589c37538aed6312dfc \
    https://github.com/ccache/ccache/releases/download/v${CCACHE_VERSION}/ccache-${CCACHE_VERSION}-linux-x86_64-glibc.tar.xz /tmp/ccache-amd64.tar.xz
RUN tar -xJf /tmp/ccache-${TARGETARCH}.tar.xz -C /usr/local/bin --strip-components=1 \
      --wildcards '*/ccache' \
 && rm /tmp/ccache-*.tar.xz \
 && ccache --version | head -1

# Python: same venv as the base image (/opt/venv, already on PATH).
COPY requirements.txt constraints.txt /tmp/py/
RUN --mount=type=cache,target=/root/.cache/pip,sharing=locked \
    pip install -r /tmp/py/requirements.txt -c /tmp/py/constraints.txt \
 && rm -rf /tmp/py

# CMSIS device packs for pyocd targets that aren't built in, pinned by checksum.
# Passed per board via the hardware map: runner_params --tool-opt=--pack=<file>.
# ADD --chmod also applies to the directory it creates (0644, not traversable);
# it is reset to 0755 below.
# This avoids pyocd's ~150 MB pack index and an unpinned "latest" download.
ADD --chmod=0644 --checksum=sha256:ec99e31770aa2d80b0b78f624f3a4728f1fc1baddf979437bdf096ce3c46aef7 \
    https://mcuxpresso.nxp.com/cmsis_pack/repo/NXP.MCXA153_DFP.26.09.00.pack /opt/cmsis-packs/NXP.MCXA153_DFP.26.09.00.pack

# Writable locations for an arbitrary UID. /workdir and /ccache are mountpoints for
# named volumes; Docker copies this mode into a new, empty volume.
RUN mkdir -p /home/ci /workdir /ccache \
 && chmod 1777 /home/ci /workdir /ccache \
 && chmod 0755 /opt/cmsis-packs
ENV HOME=/home/ci \
    CCACHE_DIR=/ccache \
    CCACHE_MAXSIZE=5G

USER 1000:1000
WORKDIR /workdir

LABEL org.opencontainers.image.description="Zephyr v4.5.0 / SDK 1.0.1 CI image (arm + x86_64 + riscv64 + native_sim)" \
      org.opencontainers.image.base.name="ghcr.io/embeddedcontainers/zephyr:base-1.0.1SDK"
