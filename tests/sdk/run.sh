#!/usr/bin/env bash
# Exercise a disposable server created by the restart fixture.
set -euo pipefail
cd "$(dirname "$0")"
unset PYTHONOPTIMIZE
[[ ${TEST_ONLY:-} == yes && ${MILVUS_URI:-} =~ ^http://127\.0\.0\.1:[0-9]+$ ]] || {
    echo 'Expected the private loopback test fixture' >&2
    exit 2
}
cache="$(realpath ../../.cache/testsdk)"
py=$cache/venv/bin/python
case "${1:-}" in
    clients)
        export NODE_PATH="$cache/node_modules"
        timeout 60 node check.js "${MILVUS_URI#http://}"
        timeout 60 "$cache/go-check" "${MILVUS_URI#http://}"
        timeout 60 java -cp "$cache:$(cat "$cache/classpath")" Check "$MILVUS_URI"
        exec "$py" -Bu suite.py clients
        ;;
    bulk) exec "$py" -Bu transfer.py ;;
    *) echo 'Expected clients or bulk' >&2; exit 2 ;;
esac
