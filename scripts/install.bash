#!/usr/bin/env bash
#desc           :Installs beets-manager and beet into one uv tool environment at the locked versions.
#===============================================================================

set -euo pipefail

# The requirements file that carries uv.lock into uv tool install
CONSTRAINTS=''

die() {
  printf 'install.bash: %s\n' "$@" >&2
  exit 1
}

remove_constraints() {
  [[ -z $CONSTRAINTS ]] || rm -f -- "$CONSTRAINTS"
}

main() {
  local root
  root=$(CDPATH="" cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || die 'cannot find the repository'
  trap remove_constraints EXIT
  CONSTRAINTS=$(mktemp) || die 'mktemp failed'
  # uv tool install ignores uv.lock (astral-sh/uv#5815), so the lock reaches it as constraints
  uv export --project "$root" --frozen --no-dev --no-emit-project --format requirements.txt \
    --output-file "$CONSTRAINTS" > /dev/null || die 'uv export failed'
  uv tool install --force --python 3.14 --constraints "$CONSTRAINTS" \
    --with-executables-from beets "$root" || die 'uv tool install failed'
}

main "$@"
