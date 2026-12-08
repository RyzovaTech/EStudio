#!/usr/bin/env bash
# Independent Linux source builds. Dependencies are distribution-resolved;
# record actual versions. No firmware flashing or fabrication dispatch.
set -euo pipefail
engine="$1"
src="$(realpath "$2")"
out="$(realpath -m "$3")"
mkdir -p "$out"
exec > >(tee "$out/build.log") 2>&1
echo "Engine: $engine"
test -f "$out/source-provenance.json"
cat "$out/source-provenance.json"
uname -a
cat /etc/os-release
# Never persist the private Estudio checkout token into upstream jobs.
# Debian build dependencies require source package indexes.
case "$engine" in
  kicad)
    sudo sed -i -E 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources
    sudo apt-get update
    sudo apt-get install -y cmake ninja-build build-essential
    sudo apt-get build-dep -y kicad
    # KiCad 10 requires additional Linux components absent from distro build-dep.
    sudo apt-get install -y libspnav-dev libwxgtk-webview3.2-dev libpoppler-glib-dev
    dpkg-query -W libspnav-dev libwxgtk-webview3.2-dev libpoppler-glib-dev
    # The upstream FindPoppler module treats Glib as optional, but printing.cpp
    # actually requires its headers and library. Fail before compilation if absent.
    pkg-config --print-errors --exists poppler-glib
    pkg-config --modversion poppler-glib
    test -r /usr/include/poppler/glib/poppler.h
    wx-config --toolkit=gtk3 --libs gl,aui,adv,html,core,net,base,propgrid,xml,stc,richtext,webview
    launcher=()
    if [[ -n "${ESTUDIO_CCACHE_DIR:-}" ]]; then
      sudo apt-get install -y ccache
      export CCACHE_DIR="$ESTUDIO_CCACHE_DIR" CCACHE_COMPILERCHECK=content CCACHE_MAXSIZE=1500M
      unset CCACHE_SLOPPINESS
      mkdir -p "$CCACHE_DIR"
      ccache --zero-stats
      launcher=(-DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache)
    fi
    cmake -S "$src" -B "$out/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$out/install" "${launcher[@]}"
    cmake --build "$out/build" --parallel 2
    if [[ -n "${ESTUDIO_CCACHE_DIR:-}" ]]; then
      ccache --show-stats | tee "$out/compiler-cache.txt"
    fi
    cmake --install "$out/build"
    # The private install prefix is outside the system dynamic loader cache.
    # Run the freshly installed binary with only its own library directory
    # added to the loader's search path, without modifying the host ld cache.
    exe="$out/install/bin/kicad-cli"
    libdir="$out/install/lib"
    test -x "$exe"
    test -r "$libdir/libkicommon.so.10.0.8"
    env LD_LIBRARY_PATH="$libdir" ldd "$exe" | tee "$out/kicad-runtime-libraries.txt"
    if grep -F 'not found' "$out/kicad-runtime-libraries.txt"; then
      echo "Unresolved KiCad runtime dependencies"; exit 1
    fi
    grep -F "=> $libdir/libkicommon.so.10.0.8" "$out/kicad-runtime-libraries.txt"
    env LD_LIBRARY_PATH="$libdir" "$exe" version | tee "$out/kicad-version.txt"
    grep -E '(^|[^0-9])10\.0\.8([^0-9]|$)' "$out/kicad-version.txt"
    ;;
  freecad)
    # The pinned FreeCAD release uses Pixi 0.82.1 and its own locked Conda
    # environment. Ubuntu 26.04 has no FreeCAD source package.
    (
      cd "$src"
      pixi --version
      sha256sum pixi.toml pixi.lock > "$out/pixi-inputs.txt"
      pixi list --json > "$out/pixi-packages.json"
      export CMAKE_BUILD_PARALLEL_LEVEL=2
      # The vendored tree already contains the recursively pinned submodules.
      # Use the exact upstream preset without its git-submodule initialize task.
      launcher=()
      if [[ -n "${ESTUDIO_CCACHE_DIR:-}" ]]; then
        export CCACHE_DIR="$ESTUDIO_CCACHE_DIR" CCACHE_COMPILERCHECK=content CCACHE_MAXSIZE=1500M
        unset CCACHE_SLOPPINESS
        mkdir -p "$CCACHE_DIR"
        pixi run --locked ccache --zero-stats
        launcher=(-DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache)
      fi
      CFLAGS="" CXXFLAGS="" DEBUG_CFLAGS="" DEBUG_CXXFLAGS="" pixi run --locked cmake --preset conda-linux-release "${launcher[@]}"
      pixi run --locked build-release
      if [[ -n "${ESTUDIO_CCACHE_DIR:-}" ]]; then
        pixi run --locked ccache --show-stats | tee "$out/compiler-cache.txt"
      fi
      pixi run --locked install-release
      test -x build/release/bin/FreeCAD
      pixi run --locked FreeCADCmd --version
      sha256sum --check "$out/pixi-inputs.txt"
    )
    ;;
  ngspice)
    sudo apt-get update
    sudo apt-get install -y build-essential autoconf automake libtool bison flex libreadline-dev
    (cd "$src"; ./autogen.sh)
    mkdir -p "$out/build"
    (cd "$out/build"; "$src/configure" --without-x --disable-debug --prefix="$out/install"; make -j2; make install)
    "$out/install/bin/ngspice" --version
    cat > "$out/divider.cir" <<'EOF'
E1 resistor divider smoke
V1 in 0 10
R1 in mid 1k
R2 mid 0 1k
.control
op
print v(mid)
quit
.endc
.end
EOF
    "$out/install/bin/ngspice" -b "$out/divider.cir" | tee "$out/simulation.txt"
    python3 - "$out/simulation.txt" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
m = re.search(r"v\(mid\)\s*=\s*([+\-0-9.eE]+)", s)
assert m and abs(float(m.group(1))-5.0)<1e-6, "divider result missing/wrong"
print("Actual ngspice resistor divider: 5 V")
PY
    ;;
  platformio)
    python3 -m venv "$out/venv"
    "$out/venv/bin/python" -m pip install build
    "$out/venv/bin/python" -m build --wheel --outdir "$out/wheels" "$src"
    "$out/venv/bin/python" -m pip install "$out"/wheels/*.whl
    PLATFORMIO_CORE_DIR="$out/pio-home" "$out/venv/bin/pio" --version
    "$out/venv/bin/python" -m pip freeze > "$out/python-dependencies.txt"
    ;;
  *) exit 2 ;;
esac
dpkg-query -W -f='${Package}\t${Version}\n' > "$out/system-packages.tsv"
echo "Independent source build and basic runtime smoke passed: $engine"
