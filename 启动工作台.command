#!/bin/zsh
set -e
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if curl -fsS --max-time 2 http://127.0.0.1:8765/jobs >/dev/null 2>&1; then
  open "http://127.0.0.1:8765/${SNOWFOXCUT_QUERY:+?$SNOWFOXCUT_QUERY}"
else
  SNOWFOXCUT_OPEN=1 uv run --directory backend python -m snowfoxcut.server
fi
