#!/bin/sh
# Install the pinned preview renderer into the supplied bin directory.
set -eu
case "$(uname -s)-$(uname -m)" in
    Linux-aarch64) platform=linux-aarch64; checksum=ce88b04194046daec4ba2cea05180baddd7451c38ed8631291a34a203fc5c330 ;;
    Linux-x86_64) platform=linux-x86_64; checksum=a926c0277572b40c977ec0721de09b45d11d2518c883bab652f7911418e41128 ;;
    Darwin-arm64) platform=macos-aarch64; checksum=74604840d56a14f817e10f1728c8cf6f61ca4b418e07e3fedd967e9b0bfb046f ;;
    Darwin-x86_64) platform=macos-x86_64; checksum=a6464e576b2040b8b0cc571c6b39e1fae15754c7d21125b162a5d8f53e22b675 ;;
    *) echo "Unsupported rhwp platform" >&2; exit 1 ;;
esac
dest=${1:?destination bin directory required}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fLsS --retry 3 "https://github.com/edwardkim/rhwp/releases/download/v0.9.3/rhwp-v0.9.3-$platform.tar.gz" -o "$tmp/release.tgz"
python3 -c 'import hashlib, sys; sys.exit(hashlib.file_digest(open(sys.argv[1], "rb"), "sha256").hexdigest() != sys.argv[2])' "$tmp/release.tgz" "$checksum"
tar -xzf "$tmp/release.tgz" -C "$tmp"
install -m 755 "$tmp/rhwp/rhwp" "$dest/rhwp"
"$dest/rhwp" --help >/dev/null
