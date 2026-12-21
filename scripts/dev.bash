#!/usr/bin/env bash
#desc           :Serves the web app on fixture data: the API on 127.0.0.1:8339 and the Vite dev server, which reloads the pages on each edit, on 127.0.0.1:5173.
#===============================================================================

set -euo pipefail

# Each server runs as a job of its own process group, so that stopping a job stops
# the processes that npm and uv start under it.
stop_jobs() {
  local job
  for job in $(jobs -p); do
    kill -- "-$job" 2> /dev/null || true
  done
  wait
}

main() {
  local root
  root=$(CDPATH="" cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
  cd -- "$root"
  set -m
  trap stop_jobs EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  # A job in the background reads no terminal, so neither server gets one.
  uv run --frozen python -m tests.interfaces.web.dev < /dev/null &
  npm --prefix web run dev:vite < /dev/null &
  printf 'open http://127.0.0.1:5173/ once both servers are up; Ctrl+C stops them\n'
  # Whichever server stops first stops the other.
  wait -n
}

main "$@"
