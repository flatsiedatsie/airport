#!/bin/bash
set -e

# Builds the portable UxPlay in the uxplay folder of this addon.
# Run it on a 64-bit Candle controller (Debian 13, Trixie) with gcc, make and git. It does not install anything.
#
# usage: ./build_uxplay.sh /home/pi/uxplay-build

VERSION=v1.73.7
COMMIT=df67c212a433cf6dda3676dd40c097900d24e645

if [ -z "$1" ] || [ -e "$1" ]; then
    echo "Please provide the path of a new build folder"
    exit 1
fi
mkdir -p "$1"
cd "$1"
BUILD_DIR="$PWD"
LIB=usr/lib/aarch64-linux-gnu

mkdir debs debs-bundle sysroot tools unpacked

echo "Downloading source"
git clone -q --depth 1 --branch "$VERSION" https://github.com/FDH2/UxPlay src
if [ "$(git -C src rev-parse HEAD)" != "$COMMIT" ]; then
    echo "Error: the source is not the expected commit"
    exit 1
fi

echo "Downloading packages. They are only unpacked in the build folder."
cd "$BUILD_DIR/debs"
apt-get download cmake cmake-data libjsoncpp26 librhash1
for i in *.deb; do dpkg -x "$i" ../tools; done
rm ./*.deb
apt-get download libplist-dev libplist-2.0-4 libavahi-compat-libdnssd-dev libavahi-compat-libdnssd1 libavahi-client-dev libavahi-common-dev \
    libgstreamer1.0-dev libgstreamer1.0-0 libgstreamer-plugins-base1.0-dev libgstreamer-plugins-base1.0-0 libx11-dev x11proto-dev
for i in *.deb; do dpkg -x "$i" ../sysroot; done
cd "$BUILD_DIR/debs-bundle"
apt-get download gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-x \
    libavahi-compat-libdnssd1 libgstreamer-plugins-bad1.0-0
for i in *.deb; do dpkg -x "$i" ../unpacked; done
cd "$BUILD_DIR"

# Let pkg-config find the unpacked headers
SYSROOT="$BUILD_DIR/sysroot"
for i in "$SYSROOT/$LIB"/pkgconfig/*.pc "$SYSROOT"/usr/share/pkgconfig/*.pc; do
    sed -i "s|=/usr|=$SYSROOT/usr|" "$i"
done
printf 'Name: orc\nDescription: placeholder, its headers are not needed\nVersion: 0.4.41\n' > "$SYSROOT/$LIB/pkgconfig/orc-0.4.pc"
rm "$SYSROOT/$LIB/libX11.so" "$SYSROOT/$LIB/libX11.a"
ln -s "/$LIB/libX11.so.6" "$SYSROOT/$LIB/libX11.so"

echo "Building"
export PKG_CONFIG_PATH="$SYSROOT/$LIB/pkgconfig:$SYSROOT/usr/share/pkgconfig"
export CFLAGS="-fstack-protector-strong -D_FORTIFY_SOURCE=2"
export CXXFLAGS="$CFLAGS"
# The rpath makes UxPlay look for libraries in its own lib folder first, wherever the addon is
LD_LIBRARY_PATH="$BUILD_DIR/tools/$LIB" nice -n 19 tools/usr/bin/cmake -S src -B build \
    -DCMAKE_ROOT="$BUILD_DIR/tools/usr/share/cmake-3.31" \
    -DCMAKE_BUILD_TYPE=Release \
    -DNO_MARCH_NATIVE=ON \
    -DCMAKE_PREFIX_PATH="$SYSROOT/usr" \
    -DCMAKE_LIBRARY_PATH="$SYSROOT/$LIB" \
    -DCMAKE_INCLUDE_PATH="$SYSROOT/usr/include" \
    -DCMAKE_SKIP_RPATH=ON \
    "-DCMAKE_EXE_LINKER_FLAGS=-Wl,--as-needed -Wl,--disable-new-dtags -Wl,-rpath,\\\$ORIGIN/lib -Wl,-z,relro,-z,now"
LD_LIBRARY_PATH="$BUILD_DIR/tools/$LIB" nice -n 19 make -C build -j2

echo "Collecting files"
mkdir -p uxplay/lib uxplay/gstreamer-1.0
strip -o uxplay/uxplay build/uxplay
cp src/LICENSE uxplay/LICENSE
cp -L "unpacked/$LIB/libdns_sd.so.1" "unpacked/$LIB/libgstcodecparsers-1.0.so.0" uxplay/lib/
for i in app autodetect audioconvert audioresample debug level libav playback videoconvertscale videoparsersbad volume ximagesink; do
    cp "unpacked/$LIB/gstreamer-1.0/libgst$i.so" uxplay/gstreamer-1.0/
done
chmod 644 uxplay/LICENSE uxplay/lib/* uxplay/gstreamer-1.0/*
chmod 755 uxplay/uxplay

{
    echo "UxPlay $VERSION"
    echo "Source: https://github.com/FDH2/UxPlay (commit $COMMIT)"
    echo "License: GPLv3, see LICENSE. Built without changes, with build_uxplay.sh in this addon."
    echo ""
    echo "The files in gstreamer-1.0 and lib are unmodified copies from these Debian and Raspberry Pi OS packages (LGPL 2.1 or later):"
    cd debs-bundle
    for i in *.deb; do dpkg-deb -W --showformat='${Package} ${Version}\n' "$i"; done
    echo "Their source is available from https://deb.debian.org/debian and https://archive.raspberrypi.com/debian"
} > uxplay/README.txt

echo "Done. Copy this folder into the addon: $BUILD_DIR/uxplay"
