# Alternatives for Encrypted (`E-WIFI ENC` / `E-LAN ENC`) Dongles

Lumen is a **strictly local-first** integration and does not connect to the LuxPowerTek or EG4 cloud API.
Newer LuxPower Wi-Fi and LAN dongles ship with encrypted firmware (`E-WIFI ENC` / `E-LAN ENC`) that blocks or resets local TCP connections on port 8000, preventing Lumen's default dongle modes from connecting.

This guide covers the local alternatives you can use with Lumen, what hardware to buy, how to configure it, and what happens to your LuxPower cloud connection under each option.

---

## Quick Comparison

| Option | Extra Hardware | Lumen Mode | Keeps LuxPower Cloud / App? | Keeps Remote OTA Updates? | Reliability & Speed |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Firmware downgrade / non-ENC profile** | None | `client` or `server` | **Yes** | **Yes** | Good (5s-30s, subject to dongle stability) |
| **2. RS485-to-Ethernet / Wi-Fi gateway** | ~£20-£35 (e.g. Waveshare, Elfin) | `modbus_tcp` | **No** (replaces dongle on `INV485`) | **No** (plug dongle back in temporarily when needed) | **Best** (fast, rock-solid, no dongle lockups) |
| **3. USB-to-RS485 adapter** | ~£10-£25 (isolated FTDI adapter) | `modbus_rtu` | **No** (replaces dongle on `INV485`) | **No** (plug dongle back in temporarily when needed) | **Best** (direct serial, lowest latency) |
| **4. Older non-ENC LuxPower dongle** | ~£30-£60 (if sourced) | `client` or `server` | **Yes** | **Yes** | Good (risk of being updated to ENC) |

---

## Will I Lose My LuxPower Cloud Server Connection?

Whether you keep the official LuxPower cloud connection (LuxPowerView app, web portal, and remote OTA firmware updates) depends on whether the official dongle stays connected to the inverter's communication bus:

- **If you keep the official dongle (Option 1 or Option 4):**
  You **keep** the LuxPower cloud connection.
  Standard non-ENC LuxPower dongles push telemetry to `server.luxpowertek.com` while simultaneously serving local connections on TCP port 8000.
- **If you wire an RS485 adapter directly to the inverter (Option 2 or Option 3):**
  On most LuxPower inverters (LXP, SNA, ACS, and rebranded equivalents), the `INV485` RS485 bus is **physically shared** with the plug-in Wi-Fi/LAN dongle port.
  Standard Modbus RTU only supports **one master** on a bus at a time.
  Because you must unplug the LuxPower dongle to avoid bus collisions, **you will lose the LuxPower cloud server connection**, the official mobile app, cloud history, and remote OTA firmware updates while the RS485 adapter is in use.

> [!WARNING]
> **Do not splice or parallel** an RS485 adapter onto the same `INV485` bus while the LuxPower Wi-Fi dongle is still plugged in.
> Running two masters on the same RS485 bus causes packet collisions, timeouts, and erratic dropouts for both Lumen and the cloud dongle.

### What About Future Firmware Updates or Support?

Losing the cloud connection is **not permanent**.
Keep your original `E-WIFI ENC` dongle in a drawer.
If you ever need LuxPower support to inspect your inverter or push an OTA firmware update, unplug the RS485 adapter, plug the official dongle back in until the update finishes, and then swap back to your RS485 adapter.

### What You Gain by Going Direct RS485

Many users prefer direct RS485 over the official Wi-Fi dongle even when they *do* have an unencrypted dongle:

- 100% local operation with zero cloud or vendor-server dependency.
- Faster, more reliable polling (down to 2-5 seconds) without Wi-Fi dongle lockups or reboots.
- Full support for Lumen's register discovery (`Undecoded registers`, `lumen.discover_sweep`) and raw register read/write services.

---

## Option 1: Request a Non-ENC Firmware Profile from Support

Before buying extra hardware, try asking your installer or LuxPower technical support to switch your dongle off the encrypted firmware profile.

1. Locate your **10-character dongle serial number** (printed on the dongle sticker, e.g. `BA12345678`).
2. Contact your installer or regional LuxPower support team.
3. Explain that you use local Home Assistant monitoring and ask them to provision or downgrade your dongle from `E-WIFI ENC` (or `E-LAN ENC`) to the standard unencrypted `E-WIFI` / `E-LAN` firmware that allows local TCP port 8000 access.

**Pros:**
- Zero extra hardware and zero rewiring.
- Keeps the LuxPower cloud portal, mobile app, and remote OTA updates working alongside Lumen.

**Cons:**
- End-users cannot downgrade the firmware themselves; it requires installer or support backend access.
- Support may decline depending on region or hardware revision, and future automatic firmware pushes could re-enable encryption.

---

## Option 2: RS485-to-Ethernet / Wi-Fi Gateway (`modbus_tcp`)

This is the **recommended hardware alternative** if your Home Assistant server is not right next to the inverter.
An RS485-to-Ethernet (or Wi-Fi) gateway wires to the inverter's RS485 port and exposes standard Modbus TCP on your LAN.

### Compatible Adapters to Buy

Look for an adapter that explicitly supports **Modbus TCP to Modbus RTU conversion** (also called a "Modbus Gateway" mode) rather than raw serial-over-TCP passthrough only:

- **Waveshare RS485 TO ETH (B)** (DIN-rail / wall-mount, 9-24V DC power input, industrial isolation).
- **Waveshare RS485 TO POE ETH (B)** (same as above, powered directly over PoE Ethernet so no separate power brick is needed near the inverter).
- **Waveshare RS485 TO WIFI/ETH** (good choice if you cannot run an Ethernet cable to the inverter).
- **Elfin-EE11** (Ethernet) or **Elfin-EW11** (Wi-Fi) - compact and inexpensive; requires an external 5V-18V DC (or 5V-36V DC depending on revision) power supply.
- **USR-TCP232-304** (Ethernet) or **USR-W610** (Wi-Fi) with Modbus gateway mode enabled.

### Gateway Configuration

Log into the adapter's web UI (or vendor configuration tool) and configure:

- **Network:** Assign a static IP or DHCP reservation on your LAN.
- **Work Mode:** `TCP Server`.
- **Protocol / Transfer Mode:** **Modbus TCP to RTU** (Modbus Gateway).
  Do **not** use raw transparent TCP mode, as Lumen's `modbus_tcp` transport sends standard Modbus TCP frames.
- **Local Port:** `502` (Lumen's default Modbus TCP port).
- **Serial Settings:**
  - **Baud rate:** `19200` (default on most LuxPower inverters; try `9600` if your inverter does not respond)
  - **Data bits:** `8`
  - **Parity:** `None`
  - **Stop bits:** `1`

### Lumen Configuration (`modbus_tcp`)

In Home Assistant, go to **Settings -> Devices & Services -> Add Integration -> Lumen**:

- **Connection mode:** `modbus_tcp`
- **Host:** Your gateway's LAN IP address
- **Port:** `502`
- **Modbus unit ID:** `1` (default)
- **Dongle serial / Inverter serial:** Leave blank to auto-detect (Lumen will probe the inverter serial automatically and use `MODBUSTCP0` as the gateway identifier).

---

## Option 3: Direct USB-to-RS485 Adapter (`modbus_rtu`)

If your Home Assistant machine (Raspberry Pi, mini PC, or NUC) is located close enough to run a twisted-pair cable to the inverter, you can connect directly over USB without any network gateway.

### Compatible Adapters to Buy

Always prefer an **electrically isolated** adapter with an FTDI chipset when connecting a computer directly to a high-voltage power inverter.
Isolation protects your Home Assistant host from ground loops and voltage transients:

- **Waveshare USB TO RS485** (industrial FT232RL/FT232RNL with TVS surge protection; the isolated variant is recommended).
- **DSD TECH SH-U11G** (isolated FTDI FT232 USB-to-RS485 adapter).
- Any genuine **FTDI FT232** isolated USB-to-RS485 adapter (avoid unisolated ultra-cheap adapters where possible).

### Lumen Configuration (`modbus_rtu`)

In Home Assistant, go to **Settings -> Devices & Services -> Add Integration -> Lumen**:

- **Connection mode:** `modbus_rtu`
- **Serial port:** Your adapter's device path, e.g. `/dev/ttyUSB0` (prefer a persistent `/dev/serial/by-id/...` path so it does not change across reboots).
- **Baud rate:** `19200` (default; try `9600` if your inverter uses 9600)
- **Modbus unit ID:** `1` (default)
- **Dongle serial / Inverter serial:** Leave blank to auto-detect (Lumen will read the inverter serial automatically and use `MODBUSRTU0` as the gateway identifier).

---

## Option 4: Source an Unencrypted LuxPower Dongle

Some installers or secondary-market sellers still have older stock of standard `E-WIFI` or `E-LAN` dongles running non-encrypted firmware.

**Pros:**
- Plug-and-play replacement that keeps the LuxPower cloud portal and works with Lumen's `client` / `server` modes on port 8000.

**Cons:**
- Sellers rarely guarantee which firmware is pre-installed, so you may still receive an `ENC` unit.
- Because the dongle connects to LuxPower's cloud servers, a future remote firmware update could re-enable encryption unless updates are avoided.

---

## RS485 Wiring Notes (`INV485`)

Always verify the exact pinout in your specific inverter model's manual before connecting any cables.

On most LuxPower inverters, the `INV485` RJ45 communication port uses:

| Inverter RJ45 Pin | Signal | Adapter Terminal |
| :--- | :--- | :--- |
| **Pin 8** | `RS485-A` (`+`) | `A` / `RS485+` / `D+` |
| **Pin 7** | `RS485-B` (`-`) | `B` / `RS485-` / `D-` |

- Looking straight into the RJ45 socket with the locking tab facing down, Pin 1 is on the left and Pin 8 is on the right.
- Use a twisted pair from standard Cat5e/Cat6 Ethernet cable (for example, the brown and white/brown pair for pins 7 and 8 in T568B).
- **Polarity troubleshooting:** If Lumen cannot connect (`cannot_connect` during setup), swap the `A` and `B` wires on the adapter terminal block.
  Reversing RS485 A/B will not damage the inverter or the adapter.
- **Keep cables short and tidy**, and avoid running low-voltage RS485 cable directly parallel to high-current AC or PV DC conductors.

---

## Local Network Security Note

Neither local dongle port `8000` nor Modbus TCP port `502` uses authentication or encryption, and both allow writing inverter settings.
Keep your inverter dongle or RS485-to-Ethernet gateway on a trusted local network or isolated IoT VLAN, and **never** port-forward port `8000` or port `502` to the internet.
