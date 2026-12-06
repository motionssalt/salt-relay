#!/usr/bin/env bash
set -euo pipefail
root="$1"
mkdir -p "$root"
if [[ ! -x "$root/ffmpeg" || ! -x "$root/ffprobe" ]]; then
  archive=$(mktemp)
  trap 'rm -f "$archive"' EXIT
  release=autobuild-2026-12-06-12-40
  asset=ffmpeg-n8.1.4-4-g49be4137df-linux64-gpl-8.1.tar.xz
  curl -fsSL --retry 2 --connect-timeout 15 --max-time 120 \
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/$release/$asset" -o "$archive"
  echo "8b309a5a7024eb1b5e34d2fed70a329f5194b50cdfbcd5b26ddff9f879a78089  $archive" | sha256sum -c -
  tar -xJf "$archive" -C "$root" --strip-components=2 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe'
fi
for tool in ffmpeg ffprobe; do
  version=$("$root/$tool" -version)
  grep -q 'n8.1.4-4-g49be4137df-20261206' <<< "$version"
  printf '%s\n' "${version%%$'\n'*}"
done
