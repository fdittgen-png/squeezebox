#!/bin/sh
# Builds the setup program. The programs for the device must have been built before (radio/build-device.sh and
# radio/build-device.sh touch).
#   installer/build.sh            for Windows: out/SqueezeboxSetup.exe
#   installer/build.sh linux      for this computer: out/squeezebox-setup
#   installer/build.sh mac        on a Mac, for all Macs: out/SqueezeboxSetup-Mac.zip
set -eu
cd "$(dirname "$0")"
R=../radio
rm -rf payload; mkdir -p payload/common/fonts out
cp $R/tools/trial-start.sh place.sh payload/common/
cp $R/image/files/usr/sbin/sbradio-run payload/common/run
cp $R/assets/fonts/* payload/common/fonts/
cp $R/third_party/certifi/certifi/cacert.pem payload/common/ca-bundle.crt
v=$(sed -n 's/^#define SBRADIO_VERSION "\(.*\)"/\1/p' $R/src/app.h)
payload() { # ID PROGRAM DIRECTORY
  mkdir -p payload/$1
  cp $3/$2 $3/shairport-sync payload/$1/
  sed "s/@NAME@/$2/" $R/image/files/etc/init.d/squeezeplay > payload/$1/init-squeezeplay
  echo "$2 $v $(sha256sum $3/$2 | cut -c1-12)" > payload/$1/version
}
payload baby sbradio $R/out
# The app refuses a Touch for now, so it can be built without its program; the tests need it.
[ ! -f $R/out/touch/sbtouch ] || payload fab4 sbtouch $R/out/touch
export CGO_ENABLED=0
if [ "${1:-windows}" = windows ]; then
  # Icon, and the description that Windows shows for the program
  go run github.com/tc-hib/go-winres@v0.3.3 simply --arch amd64 --icon icon.png --manifest gui --product-name "Squeezebox Setup" \
    --file-description "Squeezebox Setup" --original-filename SqueezeboxSetup.exe --product-version "$v.0" --file-version "$v.0"
  GOOS=windows GOARCH=amd64 go build -trimpath -ldflags "-s -w -H windowsgui" -o out/SqueezeboxSetup.exe .
elif [ "$1" = mac ]; then
  A="out/Squeezebox Setup.app/Contents"
  rm -rf "out/Squeezebox Setup.app" out/SqueezeboxSetup-Mac.zip; mkdir -p "$A/MacOS" "$A/Resources"
  for a in arm64 amd64; do GOOS=darwin GOARCH=$a go build -trimpath -ldflags "-s -w" -o out/mac-$a .; done
  lipo -create -output "$A/MacOS/squeezebox-setup" out/mac-arm64 out/mac-amd64
  rm out/mac-arm64 out/mac-amd64
  sips -s format icns -z 256 256 icon.png --out "$A/Resources/icon.icns" > /dev/null
  sed "s/@VERSION@/$v/" Info.plist > "$A/Info.plist"
  codesign --force --sign - "out/Squeezebox Setup.app"
  ditto -c -k --keepParent "out/Squeezebox Setup.app" out/SqueezeboxSetup-Mac.zip
else
  go build -trimpath -o out/squeezebox-setup .
fi
ls -l out
