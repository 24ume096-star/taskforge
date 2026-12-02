#!/usr/bin/env bash
# Start dockerd and the proxy forwarder (sandbox only).
# Usage: ./start-docker.sh <host-proxy-port> [bridge-port]
set -euo pipefail
PROXY_PORT="${1:?host proxy port}"
BRIDGE_PORT="${2:-38762}"
HERE="$(cd "$(dirname "$0")" && pwd)"
pgrep -x dockerd >/dev/null || (nohup dockerd >/tmp/dockerd.log 2>&1 &)
pgrep -f "tcp_forward.py $BRIDGE_PORT" >/dev/null || (nohup python3 "$HERE/tcp_forward.py" "$BRIDGE_PORT" "$PROXY_PORT" >/tmp/fwd.log 2>&1 &)
mkdir -p ~/.docker
cat > ~/.docker/config.json <<CFG
{"proxies": {"default": {"httpsProxy": "http://172.17.0.1:$BRIDGE_PORT",
  "noProxy": "localhost,127.0.0.1,pypi.org,files.pythonhosted.org,archive.ubuntu.com,security.ubuntu.com"}}}
CFG
sleep 5 && docker info --format 'docker {{.ServerVersion}} ready'
