#!/bin/bash -e


version=$(grep '"version"' manifest.json | cut -d: -f2 | cut -d\" -f2)

# Setup environment for building inside Dockerized toolchain
[ $(id -u) = 0 ] && umask 0

# Clean up from previous releases
echo "removing old files"
rm -rf *.tgz *.sha256sum package SHA256SUMS lib

ADDON_ARCH="$1"

if [ -z "${ADDON_ARCH}" ]; then
  TARFILE_SUFFIX=
else
  PYTHON_VERSION="$(python3 --version 2>&1 | cut -d' ' -f2 | cut -d. -f 1-2)"
  TARFILE_SUFFIX="-${ADDON_ARCH}-v${PYTHON_VERSION}"
fi



# Prep new package
echo "creating package"
mkdir -p lib package

# Pull down Python dependencies
pip3 install -r requirements.txt -t lib --no-cache --no-binary :all: --no-cache --prefix ""

# Put package together
#cp -r lib pkg LICENSE manifest.json *.py README.md  package/

chmod +x ./shairport64/shairport
chmod +x ./shairport64/metadata_reader
chmod +x ./shairport64/nqptp
chmod +x ./uxplay/uxplay

cp -r pkg images shairport64 uxplay licenses LICENSE *.md *.json *.py package/
find package -type f -name '*.pyc' -delete
find package -type f -name '._*' -delete
find package -type d -empty -delete
find package -type d -name '__pycache__' -prune -exec rm -rf {} +

# Generate checksums
echo "generating checksums"
cd package
find . -type f \! -name SHA256SUMS -exec shasum --algorithm 256 {} \; >> SHA256SUMS
cd -

# Make the tarball
echo "creating archive"
TARFILE="airport-${version}${TARFILE_SUFFIX}.tgz"
echo "TARFILE: $TARFILE"
tar czf ${TARFILE} package

echo "creating shasums"
shasum --algorithm 256 ${TARFILE} > ${TARFILE}.sha256sum
cat ${TARFILE}.sha256sum
#sha256sum ${TARFILE}
#rm -rf SHA256SUMS package





