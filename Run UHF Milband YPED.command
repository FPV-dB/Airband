#!/bin/zsh
project_dir=${0:A:h}
cd -- "$project_dir" || exit 1

if command -v airband >/dev/null 2>&1; then
    exec airband
elif [[ -x .venv-uhf-milband/bin/python ]]; then
    exec .venv-uhf-milband/bin/python UHF_Milband_YPED.py
else
    exec python3 UHF_Milband_YPED.py
fi
