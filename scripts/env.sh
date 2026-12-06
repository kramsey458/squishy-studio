# Source this file inside WSL. It sets the paths of the Squishy Studio
# environment. Nothing here is machine specific: every path comes from $HOME
# or from the location of this file.
#
#   source scripts/env.sh
#
# Overridable: SQUISHY_ENV (Python environment), SQUISHY_CACHE (bulk data and
# kernel caches). Both default to the WSL home directory, never /mnt/c.

SQUISHY_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SQUISHY_ROOT
export SQUISHY_ENV="${SQUISHY_ENV:-$HOME/squishy-studio-env}"
export SQUISHY_CACHE="${SQUISHY_CACHE:-$HOME/squishy-studio-cache}"

# Kernel caches and bytecode stay on the WSL disk.
export WARP_CACHE_PATH="${WARP_CACHE_PATH:-$SQUISHY_CACHE/kernels/warp}"
export TRITON_CACHE_DIR="${TRITON_CACHE_DIR:-$SQUISHY_CACHE/kernels/triton}"
export PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$SQUISHY_CACHE/pycache}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$HOME/.local/share/uv/python}"
# The uv cache and the environment are on the same disk: hard links, no copy.
export UV_LINK_MODE="${UV_LINK_MODE:-hardlink}"
export UV_CONCURRENT_DOWNLOADS="${UV_CONCURRENT_DOWNLOADS:-4}"
export UV_CONCURRENT_INSTALLS="${UV_CONCURRENT_INSTALLS:-2}"

# The WSL GPU driver libraries (libcuda, nvidia-smi).
case ":${LD_LIBRARY_PATH:-}:" in
  *:/usr/lib/wsl/lib:*) ;;
  *) export LD_LIBRARY_PATH="/usr/lib/wsl/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" ;;
esac

export PATH="$SQUISHY_ENV/bin:$HOME/.local/bin:$PATH"

# Triton compiles small C launchers at run time. When the distribution has no
# system compiler, use the user-level one that setup_env.sh installs
# (zig cc from the "ziglang" wheel, wrapped as squishy-cc and squishy-c++).
export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$SQUISHY_CACHE/kernels/zig}"
export ZIG_LOCAL_CACHE_DIR="${ZIG_LOCAL_CACHE_DIR:-$SQUISHY_CACHE/kernels/zig-local}"
if [ -z "${CC:-}" ] && [ -x "$SQUISHY_ENV/bin/squishy-cc" ]; then
  export CC="$SQUISHY_ENV/bin/squishy-cc"
fi
if [ -z "${CXX:-}" ] && [ -x "$SQUISHY_ENV/bin/squishy-c++" ]; then
  export CXX="$SQUISHY_ENV/bin/squishy-c++"
fi

# The vendored solver and this project's own packages.
export PYTHONPATH="$SQUISHY_ROOT:$SQUISHY_ROOT/third_party/nedo${PYTHONPATH:+:$PYTHONPATH}"

mkdir -p "$SQUISHY_CACHE" "$WARP_CACHE_PATH" "$TRITON_CACHE_DIR" "$PYTHONPYCACHEPREFIX"
