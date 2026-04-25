# Presto Conway

Conway's Game of Life for the Pimoroni Presto, tuned for dense motion, fading trails, per-cluster color families, ambient LEDs, and an optional NTP-synced clock.

The app runs directly on Presto's MicroPython firmware. It is designed to be visually rich first: colonies retain distinct colors, dying cells fade instead of disappearing immediately, and the rear LEDs pulse from the current simulation density.

![Representative Presto Conway screenshot](assets/screenshot.png)

## Features

- 120 x 120 Conway grid rendered onto Presto's 240 x 240 PicoGraphics surface
- Viper-accelerated Life stepping for smoother animation
- Glow and fade buffers for trails after cells die
- Five independent color families derived from the LAB Red to Blue palette
- Births inherit the dominant neighboring color family, so clusters keep their character
- Touch controls for reseeding, pausing, density changes, and palette-family rotation
- Manual rear LED updates based on population density
- Optional Wi-Fi and NTP time sync
- Clock is hidden when the device has neither NTP time nor a fresh one-time Mac sync

## Hardware

- [Pimoroni Presto](https://shop.pimoroni.com/products/presto)
- USB-C cable for deployment
- Optional 2.4 GHz Wi-Fi network for NTP

This project was developed against Pimoroni Presto firmware `v1.0.0`, based on MicroPython `1.26.0`.

## Files

- `main.py`: the MicroPython app copied to `/main.py` on the Presto
- `sync_rtc.py`: helper that writes a one-time local clock sync from macOS to the device
- `secrets.py.example`: template for Wi-Fi credentials and timezone offset
- `Roboto-Medium.af`: vector font used by the optional clock overlay

Local-only files such as `secrets.py`, downloaded firmware, and board backups are intentionally ignored by git.

## Quick Start

Install `mpremote` on your Mac if it is not already available:

```sh
python3 -m pip install --user mpremote
```

Find the Presto serial device:

```sh
ls /dev/cu.*
```

If there is exactly one `/dev/cu.usbmodem*` device, the helper scripts will use it automatically. If there are multiple serial devices, set `PRESTO_PORT`:

```sh
export PRESTO_PORT=/dev/cu.usbmodem83101
```

The manual `mpremote` commands below assume `PRESTO_PORT` is set.

Deploy the app and font:

```sh
python3 deploy.py
```

## Wi-Fi and NTP

Copy the example secrets file and edit it:

```sh
cp secrets.py.example secrets.py
```

Example:

```python
WIFI_SSID = "your_wifi_name"
WIFI_PASSWORD = "your_wifi_password"
WIFI_COUNTRY = "CA"
UTC_OFFSET_SECONDS = -7 * 60 * 60
```

Upload credentials:

```sh
mpremote connect $PRESTO_PORT cp secrets.py :secrets.py
mpremote connect $PRESTO_PORT reset
```

On boot, the app:

1. Sets the Wi-Fi regulatory country using `rp2.country()`.
2. Tries to connect using `/secrets.py`.
3. Runs `ntptime.settime()` if connected.
4. Applies `UTC_OFFSET_SECONDS` before displaying local 12-hour time.

If Wi-Fi or NTP fails, the animation still runs. The clock stays hidden unless NTP succeeds or the Mac helper has just armed a one-time local sync.

## One-Time Mac Clock Sync

Presto does not keep accurate time across power loss by itself. If you want to show the clock while the device is connected to your Mac, run:

```sh
python3 sync_rtc.py
mpremote connect $PRESTO_PORT reset
```

This writes a one-time marker to the device. The app consumes that marker on the next start and then removes it. That prevents stale time from being displayed later when the Presto is unplugged and moved somewhere without Wi-Fi.

## Touch Controls

- Center tap: reseed the world
- Left/right tap: rotate color-family mapping
- Top tap: pause or resume
- Bottom tap: cycle density and reseed
- Clock tap: turn the screen off
- Any tap while off: turn the screen back on

## Color Model

The current palette is based on Color-Hex palette `1074900`, LAB Red to Blue:

- `#ff0000`
- `#c6496d`
- `#8c53a2`
- `#5147d2`
- `#0000ff`

Instead of mapping every cell through one global red-to-blue gradient, each cell stores a color family. Survivors keep their family. Births inherit whichever family is most common among their live neighbors. This keeps separate colonies visually distinct and makes the blue/purple colors visible without washing the whole board into one gradient.

## Implementation Notes

The core arrays are compact `bytearray`s:

- `current`: current live/dead state
- `next_cells`: next live/dead state
- `energy`: fade energy after death
- `age`: live-cell age
- `shade`: palette shade index
- `cell_family`: current color family
- `next_family`: next color family

The Life step is implemented with `@micropython.viper` to reduce Python loop overhead. Rendering groups horizontal runs of equal shade and family, then draws each run with two `pixel_span()` calls for a 2 x 2 logical cell.

## Firmware

The board used for development was updated to:

```text
Presto firmware v1.0.0
MicroPython 1.26.0
```

Firmware is not committed to this repository. Download current firmware from the official Pimoroni Presto releases:

https://github.com/pimoroni/presto/releases

## Troubleshooting

If the clock does not appear:

- Confirm Wi-Fi credentials are uploaded as `/secrets.py`.
- Confirm the SSID is visible to the Presto and is 2.4 GHz.
- Run a scan from the device:

```sh
mpremote connect $PRESTO_PORT exec "import rp2, network; rp2.country('CA'); w=network.WLAN(network.STA_IF); w.active(True); print(w.scan())"
```

If the app does not start:

- Confirm `main.py` is on the device as `/main.py`.
- Confirm `Roboto-Medium.af` is on the device, or let the app fall back to the bitmap clock font.
- Run the app without installing it:

```sh
mpremote connect $PRESTO_PORT run main.py
```

If colors look too uniform:

- Tap left or right to rotate the color-family mapping.
- Tap center to reseed.
- Tap bottom to cycle density.

## License

No license has been selected yet. Treat this as source-available unless a license file is added.
