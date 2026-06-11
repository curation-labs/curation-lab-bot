#!/bin/bash
# Deploy CurationBot to a fresh Ubuntu 24.04 server
# Usage: ./deploy.sh <server-ip>

set -e
SERVER=$1
if [ -z "$SERVER" ]; then echo "Usage: ./deploy.sh <server-ip>"; exit 1; fi

echo "🚀 Deploying CurationBot to $SERVER..."

# Install Hermes
ssh root@$SERVER "curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash"

# Install Bun + GBrain
ssh root@$SERVER "curl -fsSL https://bun.sh/install | bash && source ~/.bashrc && bun install -g github:garrytan/gbrain"

# Install Node.js
ssh root@$SERVER "curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y nodejs"

# Copy config files
scp config/hermes-config.yaml root@$SERVER:~/.hermes/config.yaml
scp config/SOUL.md root@$SERVER:~/.hermes/SOUL.md
ssh root@$SERVER "mkdir -p ~/.hermes/skills/curationbot-citations"
scp config/skills/curationbot-citations/SKILL.md root@$SERVER:~/.hermes/skills/curationbot-citations/SKILL.md

# Copy ingestion scripts
scp notion-to-gbrain.mjs run-ingest.sh root@$SERVER:~/curation-lab-bot/

echo "✅ Done. Next steps on the server:"
echo "  1. Fill in ~/.hermes/.env with your API keys"
echo "  2. Run: gbrain init --pglite --embedding-model openai:text-embedding-3-small"
echo "  3. Run: cd ~/curation-lab-bot && node notion-to-gbrain.mjs"
echo "  4. Run: hermes gateway install && hermes gateway start"
