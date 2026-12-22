# Airport

This is an add-on for the Candle Controller / WebThings Gateway, designed to be installed on the Raspberry Pi. It lets AirPlay devices use the controller in two ways:

- **Audio streaming**: play music from an iPhone, iPad or Mac on the speakers of the controller. This is audio only, and it is always available while the add-on is enabled.
- **Wireless display**: mirror or extend the screen of a Mac to the display that is connected to the controller, including its sound.

## Requirements

A 64-bit Candle controller based on Debian 13 (Trixie). The add-on brings its own Shairport-sync and UxPlay, so nothing else has to be installed.

## Wireless display

The wireless display is off by default, which saves memory. Switch it on with the "Wireless display" toggle of the Airport thing. The add-on remembers the last state.

By default every device on your network can use the display. To change that, set a "Video PIN" of four digits (not 0000) in the settings of the add-on. A device then has to enter the PIN the first time it connects. If you change the PIN, all devices have to enter it again.

## Status

The included UxPlay 1.73.7 has been tested on a Raspberry Pi 4 with 64-bit Candle on Debian 13, and by the maintainer on a second Candle system. Entering a Video PIN has not been confirmed yet.

## Included software

Shairport-sync, for audio streaming
https://github.com/mikebrady/shairport-sync

nqptp, the timing companion of Shairport-sync
https://github.com/mikebrady/nqptp

UxPlay, for the wireless display
https://github.com/FDH2/UxPlay

Versions, licences and source links of everything that is included are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). The code of the add-on itself is available under the MPL-2.0 licence.

## Building

Shairport-sync was created with:

```
./configure --sysconfdir=/etc --with-alsa --with-pipewire --with-soxr --with-avahi --with-ssl=openssl --sysconfdir=/home/pi/.webthings/data/airport --with-metadata --with-airplay-2
```

To rebuild the `uxplay` folder, run `build_uxplay.sh` on a 64-bit controller with Debian 13, gcc, make and git. It needs the path of a new build folder, and doesn't install anything on the system:

```
bash build_uxplay.sh /home/pi/uxplay-build
```

Then replace the `uxplay` folder of the add-on with the one from the build folder.

`package.sh` creates the add-on package.
