#!/bin/sh
case "$1" in
  Username*) echo "zentrale" ;;
  *) printf '%s\n' "$ZENTRALE_TOKEN" ;;
esac
