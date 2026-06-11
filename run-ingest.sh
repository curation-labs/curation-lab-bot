#!/bin/bash
# Run Notion → GBrain ingestion
# Keys loaded from ~/.apikeys/.env

set -e

if [ -f ~/.apikeys/.env ]; then
  export $(grep -v '^#' ~/.apikeys/.env | xargs)
fi

cd "$(dirname "$0")"
node notion-to-gbrain.mjs >> /tmp/notion-ingest.log 2>&1
echo "DONE: $(date)" >> /tmp/notion-ingest.log
