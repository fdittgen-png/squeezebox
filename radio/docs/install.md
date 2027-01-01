# Installing on a Squeezebox Radio or Touch

Replacing firmware can leave a device unusable. This image changes neither the boot loader nor the kernel,
and the device keeps the previous version as a backup, but nobody has installed the image on a real Radio or Touch yet.
Do the trial first.

## With the setup app, on a Radio

For Windows: **[SqueezeboxSetup.exe](https://github.com/fdittgen-png/squeezebox/raw/downloads/SqueezeboxSetup.exe)**. For the Mac, build it with `installer/build.sh mac`.
The app is not signed, so the computer warns once. Windows: *More info*, *Run anyway*. Mac: open it once, then
System Settings, Privacy & Security, *Open Anyway*; allow it to look for devices in the local network.

1. On the device, once: Settings, Advanced, Remote Login, tick *Enable SSH*. The app finds it by itself.
2. **Start the trial.** It runs from the device's memory and changes nothing in its flash memory, except Wi-Fi settings if you
   change them during the trial. If a Radio makes only noise or no sound, open *Something is wrong* and choose 16 bit sound.
3. **Install**, when everything worked. The app adds the programs next to the original software (`installer/place.sh`), compares
   them, and changes the start script last. Kernel, drivers and the original software stay as they are. This way has been used
   on one real Radio.

*Back to the original software* takes the programs away again and keeps the settings in `/etc/sbradio`. A factory reset
or another firmware version also brings the original software back.

The app refuses a Touch, because `sbtouch` was never tried on a real one.

Remote Login stays on afterwards, because the app needs it for updates and for going back. Its well-known password is only a
problem if you do not trust everybody in your network. In that case set another one on the device with `passwd`; the app asks for it.

## Without Windows

- `installer/build.sh linux` builds the same app for Linux, `installer/build.sh mac` the one for the Mac.
- From a command line: `radio/tools/try-on-device.sh ADDRESS` starts the trial on a Radio, with `touch` at the end on a Touch.
- Through a Lyrion Music Server: `squeezebox-setup -image baby` writes `custom.baby.bin` and `custom.baby.version`, for the
  Touch `-image fab4` writes `custom.fab4.bin` and `custom.fab4.version`. Copy both files into the `updates` folder inside
  the server's cache folder, restart the server and connect the device to it. Then on the device: Settings, Advanced,
  Software Update.

## Going back

- **For a moment:** Settings, About (on the Radio: Settings, System, About), Original software. It runs until the device is restarted.
- **For good:** *Back to the original software* in the setup app.
- **When the new program does not start:** after three failures in a row the original software starts by itself.
- **When nothing starts, previous firmware:** disconnect the power and any battery, hold a button, connect the power and
  keep holding until the start picture appears. The boot loader then starts the backup. On the Radio it is the
  **previous (rewind)** button; for the Touch **volume up** on the remote control, pointed at the Touch.
- **When nothing starts, factory settings:** the same with the **+** button of the Radio, or **+** (add) on the remote
  control for the Touch. This deletes all settings.

Sources for these steps: [starting the previous firmware and factory reset](https://lyrion.org/reference/special-ir-keys-reset),
[custom firmware through the server](https://lyrion.org/reference/custom-firmware). The software on this side cannot
test them, because they happen in the boot loader.

## Looking inside

`ssh root@ADDRESS`, then `grep sbradio /var/log/messages` (`sbtouch` on a Touch). If it was changed for the trial, remember to switch
Remote Login off or to set a password of your own.
