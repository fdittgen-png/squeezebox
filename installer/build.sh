#!/bin/sh
# Builds the setup program. The programs for the device must have been built before (radio/build-device.sh and
# radio/build-device.sh touch).
#   installer/build.sh            for Windows: out/SqueezeboxSetup.exe
#   installer/build.sh linux      for this computer: out/squeezebox-setup
set -eu
cd "$(dirname "$0")"
R=../radio
rm -rf payload; mkdir -p payload/common/fonts out
cp $R/tools/trial-start.sh payload/common/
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
payload fab4 sbtouch $R/out/touch
export CGO_ENABLED=0
if [ "${1:-windows}" = windows ]; then
  # Icon, and the description that Windows shows for the program
  go run github.com/tc-hib/go-winres@v0.3.3 simply --arch amd64 --icon icon.png --manifest gui --product-name "Squeezebox Setup" \
    --file-description "Squeezebox Setup" --original-filename SqueezeboxSetup.exe --product-version "$v.0" --file-version "$v.0"
  GOOS=windows GOARCH=amd64 go build -trimpath -ldflags "-s -w -H windowsgui" -o out/SqueezeboxSetup.exe .
else
  go build -trimpath -o out/squeezebox-setup .
fi
ls -l out
