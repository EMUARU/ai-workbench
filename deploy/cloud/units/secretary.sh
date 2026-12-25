#!/bin/sh
exec /opt/aiw-venv/bin/python -m ai_workbench.secretary --config /home/aiw/data/config/secretary.toml "$@"
