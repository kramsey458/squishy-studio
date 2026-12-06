#!/usr/bin/env bash
# Build the Squishy Studio Python environment inside WSL. User level only:
# no apt, no sudo. Everything lands in the WSL home directory.
#
#   bash scripts/setup_env.sh authors   # the authors' pinned environment only
#   bash scripts/setup_env.sh full      # authors' pins + MuJoCo, pytest, server deps
#   bash scripts/setup_env.sh locked    # exact replay of requirements/lock-full.txt
#
# After "authors" or "full" the script writes the resolved versions to
# requirements/lock-<stage>.txt.
set -euo pipefail

STAGE="${1:-full}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/env.sh
source "$HERE/env.sh"

PYTHON_VERSION="3.14.8"
REQ="$SQUISHY_ROOT/requirements"

if ! command -v uv >/dev/null 2>&1; then
  echo "[setup] installing uv into \$HOME/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
uv --version

echo "[setup] python $PYTHON_VERSION"
uv python install "$PYTHON_VERSION"

if [ ! -x "$SQUISHY_ENV/bin/python" ]; then
  uv venv --python "$PYTHON_VERSION" "$SQUISHY_ENV"
fi
"$SQUISHY_ENV/bin/python" --version

pip_install() {
  uv pip install --python "$SQUISHY_ENV/bin/python" \
    --index-strategy unsafe-best-match "$@"
}

case "$STAGE" in
  authors)
    pip_install -r "$REQ/nedo-pinned.txt" -r "$REQ/toolchain.txt"
    ;;
  full)
    pip_install -r "$REQ/nedo-pinned.txt" -r "$REQ/toolchain.txt" -r "$REQ/extra.txt"
    ;;
  locked)
    pip_install -r "$REQ/lock-full.txt"
    ;;
  *)
    echo "unknown stage: $STAGE (use authors, full or locked)" >&2
    exit 2
    ;;
esac

# A C compiler for Triton, at user level (see requirements/toolchain.txt).
for pair in "squishy-cc:cc" "squishy-c++:c++"; do
  wrapper="$SQUISHY_ENV/bin/${pair%%:*}"
  {
    echo '#!/usr/bin/env bash'
    echo 'exec "$(dirname "$0")/python" -m ziglang '"${pair##*:}"' "$@"'
  } > "$wrapper"
  chmod +x "$wrapper"
done

if [ "$STAGE" != "locked" ]; then
  {
    echo "# Resolved by scripts/setup_env.sh $STAGE. Python $PYTHON_VERSION, linux x86_64."
    echo "--extra-index-url https://download.pytorch.org/whl/cu126"
    uv pip freeze --python "$SQUISHY_ENV/bin/python"
  } > "$REQ/lock-$STAGE.txt"
  echo "[setup] wrote requirements/lock-$STAGE.txt"
fi

"$SQUISHY_ENV/bin/python" - <<'PY'
import sys, numpy, torch, warp
print("python", sys.version.split()[0])
print("torch", torch.__version__, "cuda", torch.version.cuda, "available", torch.cuda.is_available())
print("numpy", numpy.__version__)
print("warp", warp.__version__)
PY
echo "[setup] done"
