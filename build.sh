#!/bin/sh
# Builds the Blood engine and the extension into bloodpill/. OPT=3 for speed, s for size.
# x86-64: the engine is built for any processor with AVX2. The heavy steps in wide/ are built once more for AVX-512 with VNNI, and picked when the package loads.
# ARM: one build, for Armv8.2 with the dot product (Graviton 2, Raspberry Pi 5 and newer), which is Blood's own floor there.
# ARCH=aarch64 on another machine builds for ARM with aarch64-linux-gnu-gcc. SO=<file> puts the extension somewhere else.
set -e
cd "$(dirname "$0")/native"; N=$PWD; HERE=$(uname -m); ARCH=${ARCH:-$HERE}; B=$(dirname "$N")/build/$ARCH; SO=${SO:-$(dirname "$N")/bloodpill/_native.abi3.so}
case $ARCH in
    x86_64) export BLOOD_CPU=x86-64-v3;;
    aarch64) ;;
    *) echo "bloodpill builds for x86_64 and aarch64, not $ARCH"; exit 1;;
esac
CC=${CC:-gcc}; T=; if [ $ARCH != $HERE ]; then T="--target $ARCH-unknown-linux-gnu"; CC=$ARCH-linux-gnu-gcc; fi
rm -rf "$B"; mkdir -p "$B/wide/core"
# ARM has some files of its own, with the same functions as those of the same name in core.
if [ $ARCH = aarch64 ]; then mkdir "$B/src"; cp -r core image font workspace.blood "$B/src/"; cp arm/*.blood "$B/src/core/"; cd "$B/src"; fi
blood load . | grep -v '^ok' || true
blood build bpil --release --opt ${OPT:-3} $T --emit staticlib --emit-header "$B/bpil_core.h" -o "$B/libbpil.a"
cd "$N"

WIDE=
if [ $ARCH = x86_64 ]; then
    cp wide/*.blood core/helpers.blood core/weights.blood core/wide.blood "$B/wide/core/"; echo 'Workspace { members: ["core"], toolchain: "0.0.24" }' > "$B/wide/workspace.blood"
    cd "$B/wide"; blood load . | grep -v '^ok' || true
    # Blood has no name for "AVX-512 with VNNI and nothing newer". znver4 is the nearest, and the check below refuses anything that it adds to that.
    BLOOD_CPU=znver4 blood build bpil --release --opt ${OPT:-3} --emit staticlib -o libwide.a
    # Its exports get names of their own (bq_), and everything else in it is hidden, so that the two don't meet. Blood's runtime is taken from the first build.
    mkdir parts; cd parts; ar x ../libwide.a; ENGINE=$(for f in *.o; do if nm $f 2>/dev/null | grep -q ' [tT] blood.bpil_'; then echo $f; fi; done); ld -r --force-group-allocation $ENGINE -o ../wide.o; cd ..
    for f in $(grep -ho '@export("bp_[a-z0-9_]*")' core/*.blood | cut -d'"' -f2); do echo "$f bq_${f#bp_}"; done > names; cut -d' ' -f2 names > keep
    objcopy --redefine-syms=names wide.o; objcopy --keep-global-symbols=keep wide.o
    # What it needs and the first build lacks: names for error messages, and code that frees its own kinds of value.
    nm wide.o | awk '$1 == "U" { print $2 }' | sort > needs; nm ../libbpil.a 2>/dev/null | awk 'NF == 3 && $2 != "U" { print $3 }' | sort -u > has; comm -23 needs has > lacks
    MORE=$(for f in parts/*.o; do if nm $f 2>/dev/null | awk 'NF == 3 && $2 != "U" { print $3 }' | sort | comm -12 - lacks | grep -q .; then echo $f; fi; done)
    ld -r --force-group-allocation $MORE -o more.o; objcopy --weaken more.o
    if objdump -d --no-show-raw-insn wide.o more.o | grep -E "[[:space:]](vpermb|vpermi2b|vpermt2b|vpmultishiftqb|vpcompress[bw]|vpexpand[bw]|vpsh[lr]d[a-z]*|vpopcnt[bwdq]|vpshufbitqmb|vgf2p8|gf2p8|vpmadd52|vaes|vpclmul|vdpbf16|vcvtne|sha1|sha256|vp2intersect|clzero)" > newer; then
        echo "wide/: instructions that processors with AVX-512 and VNNI may lack:"; sort newer | uniq -c | head; exit 1; fi
    WIDE="$B/wide/wide.o $B/wide/more.o"; cd "$N"
fi
INC=${INC:-$(${PYTHON:-python3} -c 'import sysconfig; print("-I" + sysconfig.get_paths()["include"])')}
$CC -O2 -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -ffp-contract=off -shared -fPIC "-I$B" -I. $INC csrc/native.c "$B/libbpil.a" $WIDE \
    -o "$SO" -lm -lpthread -Wl,--exclude-libs,ALL -Wl,--gc-sections -Wl,-z,relro,-z,now -s
ls -l "$SO"
