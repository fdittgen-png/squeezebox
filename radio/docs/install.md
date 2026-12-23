# Installing on a Squeezebox Radio

Replacing firmware can leave a device unusable. This image changes neither the boot loader nor the kernel,
and the Radio keeps the previous version as a backup, but nobody has installed it on a real Radio yet.
Do the trial first.

## 1. Trial without installing

Nothing is written to the Radio's flash, except Wi-Fi settings if you change them during the trial.

1. On the Radio: Settings, Advanced, Remote Login, on. The user is `root`, the password `1234` unless changed.
2. On the computer: `./build-device.sh`, then `tools/try-on-device.sh ADDRESS`.
3. To end it, hold the power button until the Radio is off, and switch it on again.

Please check: picture and its orientation, both knobs, all buttons, sound from loudspeaker and headphones,
line in, volume steps, brightness in a dark and a bright room, Wi-Fi signal, battery if there is one.

If there is only noise or no sound, the 24 bit output may not work on your board. Try 16 bit: on the Radio,
`mkdir -p /tmp/sb/data; echo "--bits 16" > /tmp/sb/data/options`, then `killall sbradio`.
With the installed version the file is `/etc/sbradio/options`.

## 2. Install

You need a Lyrion Music Server, because the Radio takes firmware from there. The Radio must be on mains power.

1. `./build-device.sh` and `image/build-image.sh`.
2. Copy `out/custom.baby.bin` and `out/custom.baby.version` into the `updates` folder inside the server's
   cache folder. The server shows the path under Settings, Information.
3. Restart the server and connect the Radio to it.
4. On the Radio: Settings, Advanced, Software Update. A Radio with an older version offers it by itself.

The Radio checks the image before it switches over, and keeps the version it had as a backup.

## Going back

- **For a moment:** Settings, About, Original software. It runs until the Radio is restarted.
- **For good:** remove the two `custom.baby` files from the server, restart it, start the original software and
  install the server's normal firmware under Settings, Advanced, Software Update.
- **When `sbradio` does not start:** after three failures in a row the original software starts by itself.
- **When nothing starts, previous firmware:** disconnect the power and any battery, hold the **previous (rewind)** button,
  connect the power and keep holding until the start picture appears. The boot loader then starts the backup.
- **When nothing starts, factory settings:** the same with the **+** button. This deletes all settings.

Sources for these steps: [starting the previous firmware and factory reset](https://lyrion.org/reference/special-ir-keys-reset),
[custom firmware through the server](https://lyrion.org/reference/custom-firmware). The software on this side cannot
test them, because they happen in the boot loader.

## Looking inside

`ssh root@ADDRESS`, then `grep sbradio /var/log/messages`. If it was changed for the trial, remember to switch
Remote Login off or to set a password of your own.
