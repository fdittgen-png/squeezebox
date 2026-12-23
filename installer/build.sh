#!/bin/sh
# Builds the setup program. The programs for the device must have been built before (radio/build-device.sh).
#   installer/build.sh            for Windows: out/SqueezeboxSetup.exe
#   installer/build.sh linux      for this computer: out/squeezebox-setup
set -eu
cd "$(dirname "$0")"
R=../radio
p=payload/baby
rm -rf $p; mkdir -p $p/fonts out
cp $R/out/sbradio $R/out/shairport-sync $R/image/files/usr/sbin/sbradio-run $R/tools/trial-start.sh $p/
cp $R/image/files/etc/init.d/squeezeplay $p/init-squeezeplay
cp $R/assets/fonts/*.ttf $R/assets/fonts/*.txt $p/fonts/ 2>/dev/null || cp $R/assets/fonts/* $p/fonts/
cp $R/third_party/certifi/certifi/cacert.pem $p/ca-bundle.crt
v=$(sed -n 's/^#define SBRADIO_VERSION "\(.*\)"/\1/p' $R/src/app.h)
echo "sbradio $v $(sha256sum $R/out/sbradio | cut -c1-12)" > $p/version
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
