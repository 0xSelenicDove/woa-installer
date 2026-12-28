#!/bin/sh
# Builds static aarch64 mkntfs, ntfs-3g, ntfssecaudit, wimlib-imagex and mkfs.fat for the phone.
# Run on Debian/Ubuntu (see .github/workflows/phone-tools.yml). Output: dist/phone-tools-aarch64.tar.gz
set -eu
NTFS_VER=2022.10.3
FAT_VER=4.2
WIMLIB_VER=1.14.5
export CC=aarch64-linux-gnu-gcc
OUT="$PWD/dist/stage"
rm -rf dist build; mkdir -p "$OUT" build; cd build

curl -fsSL -o ntfs-3g.tar.gz "https://github.com/tuxera/ntfs-3g/archive/refs/tags/$NTFS_VER.tar.gz"
tar xf ntfs-3g.tar.gz
(cd "ntfs-3g-$NTFS_VER" &&
  autoreconf -fi &&
  ./configure --host=aarch64-linux-gnu --disable-shared --enable-static \
    --with-fuse=internal --disable-ntfsprogs-static --disable-library \
    --disable-mount-helper --disable-mtab --without-uuid \
    LDFLAGS=-static &&
  make -j"$(nproc)" LDFLAGS=-all-static &&
  make -C ntfsprogs ntfssecaudit LDFLAGS=-all-static &&
  cp src/ntfs-3g "$OUT/ntfs-3g" && cp ntfsprogs/mkntfs "$OUT/mkntfs" &&
  cp ntfsprogs/ntfssecaudit "$OUT/ntfssecaudit")
NTFS_SRC="$PWD/ntfs-3g-$NTFS_VER"
# only the static library: with libntfs-3g.la beside it, libtool looks for it in the wrong folder
NTFS_LIB="$PWD/ntfs-lib"; mkdir "$NTFS_LIB"; cp "$NTFS_SRC/libntfs-3g/.libs/libntfs-3g.a" "$NTFS_LIB/"

# wimlib with NTFS-3G support applies an image straight to the partition, keeping permissions
curl -fsSLO "https://wimlib.net/downloads/wimlib-$WIMLIB_VER.tar.gz"
tar xf "wimlib-$WIMLIB_VER.tar.gz"
(cd "wimlib-$WIMLIB_VER" &&
  ./configure --host=aarch64-linux-gnu --disable-shared --enable-static --without-fuse \
    --with-ntfs-3g LDFLAGS=-static \
    LIBNTFS_3G_CFLAGS="-I$NTFS_SRC/include" \
    LIBNTFS_3G_LIBS="-L$NTFS_LIB -lntfs-3g -lpthread" &&
  make -j"$(nproc)" LDFLAGS=-all-static &&
  cp wimlib-imagex "$OUT/wimlib-imagex")

curl -fsSLO "https://github.com/dosfstools/dosfstools/releases/download/v$FAT_VER/dosfstools-$FAT_VER.tar.gz"
tar xf "dosfstools-$FAT_VER.tar.gz"
(cd "dosfstools-$FAT_VER" &&
  ./configure --host=aarch64-linux-gnu LDFLAGS=-static &&
  make -j"$(nproc)" &&
  cp src/mkfs.fat "$OUT/mkfs.fat")

aarch64-linux-gnu-strip "$OUT"/* || true
for f in "$OUT"/*; do file "$f" | grep -q "statically linked" || { echo "not static: $f"; exit 1; }; done
cd .. && tar -C "$OUT" -czf dist/phone-tools-aarch64.tar.gz . 
(cd dist && sha256sum phone-tools-aarch64.tar.gz > phone-tools-aarch64.tar.gz.sha256)
ls -l dist
