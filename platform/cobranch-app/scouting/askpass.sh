#!/bin/sh
# Git's askpass for scout.py: any user name, and the token from the environment as the password, so the token is
# never in a command line or a URL.
set -eu
case "${1:-}" in
  Username*) echo cobranch ;;
  *) printf '%s\n' "${COBRANCH_GIT_PASSWORD}" ;;
esac
