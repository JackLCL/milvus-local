#!/usr/bin/env bash
# Prepare clients outside any database runtime, all generated binaries stay in local/.cache.
set -euo pipefail
cd "$(dirname "$0")"
cache="$(realpath -m ../../.cache/testsdk)"
mkdir -p "$cache"
uv venv --allow-existing --python 3.11 "$cache/venv"
uv pip install --python "$cache/venv/bin/python" -r requirements.txt
if [[ "${1:-}" == python ]]; then exit; fi
cp package.json package-lock.json pom.xml "$cache/"
npm --prefix "$cache" ci --ignore-scripts --no-audit --no-fund
(cd "$cache" && mvn -q -B -ntp dependency:build-classpath -Dmdep.outputFile=classpath)
javac -cp "$(cat "$cache/classpath")" -d "$cache" Check.java
(cd gosdk && GOWORK=off go build -mod=readonly -buildvcs=false -p 4 -o "$cache/go-check" .)
