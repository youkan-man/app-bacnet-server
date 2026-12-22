#!/bin/sh
# Build the pinned native link helper without exposing any repository credential.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
prefix=${1:?usage: build.sh INSTALL_PREFIX}
case "$prefix" in /*) ;; *) echo 'INSTALL_PREFIX must be absolute' >&2; exit 2;; esac
revision=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["commit"])' "$here/upstream.lock.json")
[ "${#revision}" -eq 40 ] || exit 2
case "$revision" in *[!a-f0-9]*) exit 2;; esac
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
if [ -n "${BACNET_STACK_SOURCE:-}" ]; then
  source=$BACNET_STACK_SOURCE
  [ -f "$source/CMakeLists.txt" ] || exit 2
  # A caller-supplied checkout is for offline development. CI verifies its SHA.
else
  source=$scratch/upstream
  git init -q "$source"
  git -C "$source" remote add origin https://github.com/bacnet-stack/bacnet-stack.git
  git -C "$source" fetch --quiet --depth=1 origin "$revision"
  git -C "$source" checkout --quiet --detach FETCH_HEAD
  [ "$(git -C "$source" rev-parse HEAD)" = "$revision" ] || exit 2
fi
cmake -S "$here" -B "$scratch/build" -DBACNET_STACK_SOURCE="$source" -DCMAKE_BUILD_TYPE=Release
cmake --build "$scratch/build" -j "${NATIVE_BUILD_JOBS:-4}"
mkdir -p "$prefix/bin" "$prefix/share/bacnet-mstp/workbench-native"
cp "$scratch/build/bacnet-mstp-bridge" "$prefix/bin/"
cp "$here/mstp_bridge.c" "$here/CMakeLists.txt" "$here/build.sh" "$here/upstream.lock.json" "$prefix/share/bacnet-mstp/workbench-native/"
# Retain exact corresponding upstream source with its original notices, no .git.
if [ -d "$source/.git" ]; then
  git -C "$source" archive --format=tar.gz --prefix=upstream/ HEAD > "$prefix/share/bacnet-mstp/upstream-source.tar.gz"
else
  tar --exclude=.git -C "$source" -czf "$prefix/share/bacnet-mstp/upstream-source.tar.gz" .
fi
