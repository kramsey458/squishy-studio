#!/bin/sh
# The probe of proof 2 on a Mac of the lab (see proof2_probe.py), in a venv of the job's own.
set -u
V="${TMPDIR:-.}/tv"
mkdir -p out
LAB=$(python3 -c "import site; print(site.getsitepackages()[0])")
python3 -m venv "$V" || exit 3
"$V/bin/python" -m pip install -q --disable-pip-version-check websockets psutil pillow "playwright==1.65.*" > out/pip.log 2>&1
export PYTHONPATH="$LAB"
export PYTHONDONTWRITEBYTECODE=1
"$V/bin/python" tests/tools_mac/jobs/proof2_probe.py "$@" > out/probe.log 2>&1
echo "probe exit $?"
grep -E "^PROBE|^==|PASS|FAIL" out/probe.log | cut -c1-700
