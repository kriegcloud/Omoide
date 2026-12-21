#!/usr/bin/env bash
# Install the private ROCm 7.2.4 runtime that Omoide's GPU venvs load.
#
# The ML and vision venvs use torch 2.9.1+rocm7.2.0 "lw" wheels, which bundle
# no ROCm libraries and load the system's. Pacman moved /opt/rocm to 10.x
# (2026-11-17 .. 12-04) and torch then failed with
# "libtorch_hip.so: undefined symbol: rsmi_init" (and core-dumped once that
# symbol was preloaded). This script extracts the exact 7.2.4 packages torch
# was built against into one directory, so system upgrades cannot break it.
#
# Packages come from the Arch Linux Archive and must pass pacman-key
# signature checks before anything is extracted. The result is built in a
# staging directory and swapped in whole; run with the GPU services stopped.
#
#   packaging/install-rocm-runtime-pin.sh            # build the pin
#   packaging/install-rocm-runtime-pin.sh --check    # verify an installed pin
set -euo pipefail

readonly ARCHIVE="https://archive.archlinux.org/packages"
readonly PIN_ROOT="${OMOIDE_ROCM_PIN_ROOT:-$HOME/.local/share/omoide-portal/rocm-libs}"
readonly PIN_NAME="rocm-7.2.4"
readonly PIN_DIR="$PIN_ROOT/$PIN_NAME"
readonly PKG_CACHE="${OMOIDE_ROCM_PKG_CACHE:-$HOME/.cache/omoide/rocm-7.2.4-pkgs}"
# GPU kernel data for other architectures is deleted. R9700 = gfx1201.
readonly KEEP_GFX="${OMOIDE_ROCM_KEEP_GFX:-gfx12}"

# name-version-release exactly as torch 2.9.1+rocm7.2.0 needs them.
readonly PACKAGES=(
  hip-runtime-amd-7.2.4-1 hsa-rocr-7.2.4-1 comgr-2:7.2.4-3 rocm-llvm-libs-2:7.2.4-3
  rocm-core-7.2.4-1 rocprofiler-register-7.2.4-1 roctracer-7.2.4-1 rocm-smi-lib-7.2.0-2
  rccl-7.2.4-1 rocblas-7.2.4-3 hipblas-7.2.4-1 hipblaslt-7.2.4-1 hipsparselt-7.2.4-1
  hipfft-7.2.4-1 rocfft-7.2.4-1 hiprand-7.2.4-1 rocrand-7.2.4-1 hipsolver-7.2.4-1
  rocsolver-7.2.4-1 hipsparse-7.2.4-1 rocsparse-7.2.4-1 miopen-hip-7.2.4-1
)

# hip-runtime-amd-7.2.4-1 -> hip-runtime-amd; comgr-2:7.2.4-3 -> comgr
pkg_name() { sed -E 's/-[0-9]+:?[0-9.]*-[0-9.]+$//' <<<"$1"; }

check_pin() {
  local missing=0 lib
  for lib in libamdhip64.so.7 libhsa-runtime64.so.1 libamd_comgr.so.3 librocm_smi64.so.1 \
             librccl.so.1 librocblas.so.5 libhipblaslt.so.1 libhipsparselt.so.0 libMIOpen.so.1 \
             llvm/lib/libLLVM.so.22.0git; do
    [[ -e "$PIN_DIR/opt/rocm/lib/$lib" ]] || { echo "missing: $lib" >&2; missing=1; }
  done
  [[ -s "$PIN_DIR/MANIFEST" ]] || { echo "missing: MANIFEST" >&2; missing=1; }
  return "$missing"
}

if [[ "${1:-}" == "--check" ]]; then
  check_pin && echo "ok: $PIN_DIR"
  exit
fi

mkdir -p "$PKG_CACHE" "$PIN_ROOT"
for pkg in "${PACKAGES[@]}"; do
  name="$(pkg_name "$pkg")"
  file="$pkg-x86_64.pkg.tar.zst"
  url="$ARCHIVE/${name:0:1}/$name/${file//:/%3A}"
  for f in "$file" "$file.sig"; do
    [[ -s "$PKG_CACHE/$f" ]] && continue
    suffix="${f#"$file"}"
    curl -fsSL --retry 3 -o "$PKG_CACHE/$f.part" "$url$suffix"
    mv "$PKG_CACHE/$f.part" "$PKG_CACHE/$f"
  done
  pacman-key --verify "$PKG_CACHE/$file.sig" "$PKG_CACHE/$file" >/dev/null 2>&1 \
    || { echo "signature check failed: $file" >&2; exit 1; }
done

stage="$(mktemp -d "$PIN_ROOT/.$PIN_NAME.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
# --force-local: the epoch colon in comgr-2:... would otherwise mean host:path.
untar() { tar --force-local --zstd -xf "$PKG_CACHE/$1-x86_64.pkg.tar.zst" -C "$stage" --wildcards "$2"; }
for pkg in "${PACKAGES[@]}"; do
  untar "$pkg" 'opt/rocm/lib/*'
done
untar miopen-hip-7.2.4-1 'opt/rocm/share/miopen/*'   # MIOpen's kernel/perf databases
for dir in lib/rocblas lib/hipblaslt lib/hipsparselt lib/rocfft share/miopen; do
  [[ -d "$stage/opt/rocm/$dir" ]] || continue
  find "$stage/opt/rocm/$dir" -type f -name '*gfx*' ! -name "*$KEEP_GFX*" -delete
done
{
  echo "# Omoide private ROCm runtime; built by packaging/install-rocm-runtime-pin.sh"
  echo "# $(date -u +%Y-%m-%dT%H:%M:%SZ) keep=$KEEP_GFX"
  for pkg in "${PACKAGES[@]}"; do
    sha="$(sha256sum "$PKG_CACHE/$pkg-x86_64.pkg.tar.zst" | cut -d' ' -f1)"
    echo "$pkg $sha"
  done
} >"$stage/MANIFEST"

if [[ -e "$PIN_DIR" ]]; then
  mv "$PIN_DIR" "$PIN_DIR.previous.$$"
fi
mv "$stage" "$PIN_DIR"
trap - EXIT
rm -rf "$PIN_DIR.previous.$$"
check_pin
echo "installed $PIN_DIR ($(du -sh "$PIN_DIR" | cut -f1))"
