#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ $# -ne 2 ]]; then echo "usage: $0 PACKAGE-DIRECTORY NEW-RESULT-DIRECTORY" >&2; exit 2; fi
unset PYTHONOPTIMIZE
exec python3 -BS "$(dirname "$0")/checks.py" "$@"
