#!/usr/bin/env bash
set -euo pipefail

python3 -m sim7600_gateway.addon_config
exec python3 -m sim7600_gateway -c /data/config.toml
