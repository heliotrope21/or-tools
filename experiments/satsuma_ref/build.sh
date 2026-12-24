#!/usr/bin/env bash
# Pass any existing, patched FetchContent source directories as extra CMake
# arguments. Without overrides the checkout fetches and patches its pinned deps.
set -euo pipefail
experiment_dir="$(cd "$(dirname "$0")" && pwd)"
repo_dir="$(cd "$experiment_dir/../.." && pwd)"
build_dir="${1:?usage: bash build.sh <isolated-build-dir> [cmake options...]}"
shift
mkdir -p "$build_dir"
build_dir="$(cd "$build_dir" && pwd)"
if [[ "$build_dir" == "$repo_dir/build" || "$build_dir" == "$repo_dir" ]]; then
  echo 'Choose a separate build directory' >&2
  exit 1
fi
dejavu_dir=""
targets=(native_runner)
if [[ "${NATIVE_ONLY:-0}" != 1 ]]; then
  dejavu_dir="${DEJAVU_DIR:-$build_dir/dejavu-src}"
  dejavu_rev=f9844859d9f3be5558a8f3957029236a7d26ff65
  if [[ ! -d "$dejavu_dir" ]]; then
    git init -q "$dejavu_dir"
    git -C "$dejavu_dir" fetch --depth 1 https://github.com/markusa4/dejavu.git "$dejavu_rev"
    git -C "$dejavu_dir" switch --detach FETCH_HEAD
  fi
  if [[ "$(git -C "$dejavu_dir" rev-parse HEAD)" != "$dejavu_rev" ]]; then
    echo 'Unexpected dejavu revision' >&2
    exit 1
  fi
  git -C "$dejavu_dir" diff --quiet HEAD --
  targets+=(ref_runner ref_check)
fi
cmake -S "$repo_dir" -B "$build_dir" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_PROJECT_ortools_INCLUDE="$experiment_dir/inject.cmake" \
  -DDEJAVU_DIR="$dejavu_dir" -DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON \
  -DBUILD_TESTING=OFF -DBUILD_EXAMPLES=OFF -DBUILD_SAMPLES=OFF \
  -DBUILD_MATH_OPT=OFF -DBUILD_ROUTING=OFF -DBUILD_SCHEDULING=OFF \
  -DBUILD_PACKING=OFF -DBUILD_FLATZINC=ON -DUSE_COINOR=OFF -DUSE_SCIP=OFF \
  -DUSE_HIGHS=OFF -DUSE_PDLP=OFF -DUSE_GUROBI=ON -DUSE_XPRESS=OFF \
  -DUSE_BOP=OFF -DBUILD_absl=ON -DBUILD_Protobuf=ON -DBUILD_re2=ON \
  -DBUILD_Eigen3=ON "$@"
cmake --build "$build_dir" --target "${targets[@]}" -j "${JOBS:-8}"
if [[ "$(uname -s)" == Darwin ]]; then
  export DYLD_LIBRARY_PATH="$build_dir/lib"
fi
if [[ -n "$dejavu_dir" ]]; then
  "$build_dir/bin/ref_check"
fi
