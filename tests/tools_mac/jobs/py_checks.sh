#!/bin/sh
# The Python suites on a Mac of the lab, as one job: python -m pytest, proof 2 and proof 1 of
# docs/RANGE.md section 9. The lab's own venv has no pytest and no Python browser driver, so the
# job makes a venv in its own temp folder and installs them there (nothing else on the Mac
# changes). The lab's packages (numpy, scipy, torch, aiohttp) come from the lab's venv.
#
#   python scripts/mac_job.py run --mac m6 --name checks-1 --max-minutes 120 \
#     --push server --push physics --push laws --push tests --push scripts --push launcher \
#     --push tools --push client --push assets --push docs --push third_party --push training \
#     -- sh tests/tools_mac/jobs/py_checks.sh [pytest] [proof2] [proof1]
#
# With no word, the job runs all three. The full logs are in out/.
set -u
PARTS="${*:-pytest proof2 proof1}"
V="${TMPDIR:-.}/tv"
mkdir -p out
LAB=$(python3 -c "import site; print(site.getsitepackages()[0])")
python3 -m venv "$V" || { echo "py_checks: no venv"; exit 3; }
"$V/bin/python" -m pip install -q --disable-pip-version-check pytest websockets psutil pillow trimesh "playwright==1.65.*" > out/pip.log 2>&1
echo "py_checks: pip exit $?"
tail -2 out/pip.log
export PYTHONPATH="$LAB"
export PYTHONDONTWRITEBYTECODE=1
RC=0
for part in $PARTS; do
  case "$part" in
    pytest)
      "$V/bin/python" -m pytest -q -p no:cacheprovider --continue-on-collection-errors > out/pytest.log 2>&1
      echo "py_checks: pytest exit $?"
      grep -E "^(FAILED|ERROR) " out/pytest.log | cut -c1-200 | head -60
      tail -3 out/pytest.log
      ;;
    proof2)
      "$V/bin/python" tests/e2e/range_page_proof.py --out out/proof2 --json out/proof2.json > out/proof2.log 2>&1
      echo "py_checks: proof2 exit $?"
      grep -E "PASS|FAIL" out/proof2.log | cut -c1-220 | tail -40
      ;;
    proof1)
      "$V/bin/python" tests/server/range_proof.py --json out/proof1.json > out/proof1.log 2>&1
      echo "py_checks: proof1 exit $?"
      tail -25 out/proof1.log | cut -c1-220
      ;;
  esac
done
exit $RC
