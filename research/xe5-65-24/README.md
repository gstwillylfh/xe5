# X-E5 1.12: 65:24, run from the SD card

This adds **65:24** to the X-E5 1.12 still-image `IMAGE SIZE` choices for L,
M and S:

| Size | Pixels |
| --- | ---: |
| L | 7728 x 2856 |
| M | 5472 x 2024 |
| S | 3888 x 1432 |

The result is an XP5 SD-boot-v2 word patch. It contains no firmware bytes:
`FUJIMOD.BIN` carries 13 checked old/new 32-bit words. The stock loader verifies
the installed firmware, every old word, and the patch CRC before changing RAM.
It never writes internal flash.

This is static-research output, not a hardware-tested release. Do not rely on
it for photographs that matter. A stock startup should resume if a word check
or the patch file fails.

## What is changed

The stock engine already:

- maps aspect value 4 to the 24:65 numerator/denominator pair,
- calculates the 65:24 live-view geometry,
- carries the selected aspect into the capture pipeline, and
- contains the `MODE_ASPECT_65_24` name.

The stock camera-app only disables aspect 4 in the camera-mode availability
table and leaves its L/M/S image dimensions at zero. The patch enables aspect 4
in the same still modes as 16:9 and supplies dimensions rounded to the nearest
8 pixels, matching Fujifilm's native GFX100RF 65:24 output convention.

The camera-app stream is pinned to SHA-256:

```text
eb627807dbca12cb156a5cbcb049277e1a93632f120a930a6a549a5ba7e331e2
```

## Build

Supply the same official X-E5 1.12 `FWUP0036.DAT` you are licensed to use.
Unpack it with `open-camera-firmware`, then build both card files:

```powershell
node C:\src\open-camera-firmware\open-camera-firmware.mjs unpack FWUP0036.DAT unpacked

python research\xe5-65-24\xe5_xpan.py card `
    unpacked\stream_02_0x9c02bc.bin `
    build\xe5-xpan

python research\xe5-65-24\xe5_xpan.py verify build\xe5-xpan\FUJIMOD.BIN
```

Copy `marble_init.bin` and `FUJIMOD.BIN` to the root of a FAT32 or exFAT card.
Do not put `FWUP0036.DAT` on this card. With the camera off, insert the card,
hold both the front and rear command dials pressed, and switch the camera on.
Switching on without that hold starts the camera's own firmware.

If the patch is refused, power off normally and remove the card. Do not attempt
to flash the patch as a Fujifilm update.

## Check

```powershell
python research\xe5-65-24\test_xe5_xpan.py
```
