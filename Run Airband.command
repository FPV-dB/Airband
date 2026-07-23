#!/bin/zsh
project_dir=${0:A:h}
cd -- "$project_dir" || exit 1

if command -v airband >/dev/null 2>&1; then
    exec airband
elif [[ -x .venv-airband/bin/python ]]; then
    exec .venv-airband/bin/python airband.py
else
    exec python3 airband.py
fi
