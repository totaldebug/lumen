<a name="readme-top"></a>

[![Release][release-shield]][release-url]
[![Stargazers][stars-shield]][stars-url]
[![Open in Marketplace][hacs-shield]][hacs-url]

![GitHub last release date][gh-last-release-date]
![GitHub last commit][gh-last-commit]

[![Contributors][contributors-shield]][contributors-url]
[![Forks][forks-shield]][forks-url]
[![Issues][issues-shield]][issues-url]

![codecov][codecov-shield]
![Code size][code-size]

[![MIT License][license-shield]][license-url]
[![LinkedIn][linkedin-shield]][linkedin-url]

<!-- PROJECT LOGO -->
<br />
<div align="center">
  <a href="https://github.com/totaldebug/lumen">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/totaldebug/lumen/main/assets/branding/assets/logo.png">
      <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/totaldebug/lumen/main/assets/branding/assets/logo-light.png">
      <img src="https://raw.githubusercontent.com/totaldebug/lumen/main/assets/branding/assets/logo.png" alt="Lumen Logo" width="450">
    </picture>
  </a>

  <h3 align="center">Lumen</h3>

  <p align="center">
    An efficient, modern LuxPower inverter integration for Home Assistant - with register discovery.
  </p>
    <br />
    <a href="https://github.com/totaldebug/lumen/issues/new?labels=type%2Fbug&template=bug_report.yml">Report Bug</a>
    ·
    <a href="https://github.com/totaldebug/lumen/issues/new?labels=type%2Ffeature&template=feature_request.yml">Request Feature</a>
    ·
    <a href="https://github.com/totaldebug/lumen/issues/new?labels=type%2Fregister-discovery&template=register_report.yml">Register Report</a>
</div>

<!-- TABLE OF CONTENTS -->
<details>
  <summary>Table of Contents</summary>
  <ol>
    <li>
      <a href="#about-the-project">About The Project</a>
      <ul>
        <li><a href="#built-with">Built With</a></li>
      </ul>
    </li>
    <li><a href="#getting-started">Getting Started</a></li>
    <li><a href="#features">Features</a></li>
    <li><a href="#compatibility">Compatibility</a></li>
    <li><a href="#diagnostics--bug-reports">Diagnostics &amp; Bug Reports</a></li>
    <li><a href="#development">Development</a></li>
    <li><a href="#roadmap">Roadmap</a></li>
    <li><a href="#sponsor">Sponsor</a></li>
    <li><a href="#contributing">Contributing</a></li>
    <li><a href="#license">License</a></li>
    <li><a href="#contact">Contact</a></li>
    <li><a href="#acknowledgments">Acknowledgments</a></li>
  </ol>
</details>

<!-- ABOUT THE PROJECT -->
## About The Project

**Lumen - LuxPower Inverter for Home Assistant** is a ground-up rewrite of the LuxPython integration: a layered, testable codebase with modern Home Assistant idioms and one feature neither the original nor lxp-bridge has - it watches for registers it doesn't understand and logs them so their meaning can be worked out.

* **Layered & testable** - framing, the register map, and discovery live in the standalone, Home-Assistant-free [luxmodbus](https://github.com/totaldebug/luxmodbus) library; this repository is the thin Home Assistant glue (config flow, coordinator, entities).
* **One declarative register map** drives decoding *and* entity generation.
* **Register discovery** surfaces undecoded registers as a diagnostic sensor and an event, turning unknown numbers into something you can investigate.

> Replaces the `luxpower` domain with `lumen`, so both can run side by side during migration.
> Moving from the original LuxPython integration?
> See the [migration notes](docs/migration.md).
> Have an encrypted `E-WIFI ENC` / `E-LAN ENC` dongle?
> See [encrypted dongle alternatives](docs/encrypted-dongle-alternatives.md).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

### Built With

[![Python][python-shield]][python-url]
[![Home Assistant][ha-shield]][ha-url]
[![luxmodbus][luxmodbus-shield]][luxmodbus-url]

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- GETTING STARTED -->
## Getting Started

[![Open in Home Assistant - Add to Marketplace][my-hacs-shield]][hacs-url]

1. Click the **Open in Home Assistant** button above, or add this repository manually as a custom repository in Marketplace.
2. Install **Lumen - LuxPower Inverter** and restart Home Assistant.
3. Add the integration from **Settings -> Devices & Services** and select your connection mode (`client`, `server`, `modbus_tcp`, or `modbus_rtu`).
   Leave the dongle and inverter serial fields blank in `client`, `modbus_tcp`, or `modbus_rtu` mode to auto-detect them.

Useful guides:

* [Migration Notes (from LuxPython)](docs/migration.md)
* [Encrypted Dongle Alternatives](docs/encrypted-dongle-alternatives.md)
* [Release Notes](https://github.com/totaldebug/lumen/releases)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Features

### What Sets Lumen Apart

* **Live Register Discovery:** Watches for registers your inverter returns that are not yet in the register map, surfaces them via an *Undecoded registers* diagnostic sensor and a `new_register_seen` event (persisted across restarts), and provides a `lumen.discover_sweep` action to probe wider register ranges on demand.
* **Four Local-First Transports (Zero Cloud Required):** Supports Wi-Fi/LAN dongle **client** and **server** modes, direct RS485-to-Ethernet (**Modbus TCP**, e.g. Waveshare/Elfin), and direct USB-to-RS485 (**Modbus RTU**), with automatic dongle and inverter serial detection during setup.
* **Parallel Inverter Groups:** Assign multiple inverters to a shared parallel group name to automatically expose aggregated power, energy, and online-inverter sensors.
* **Per-Battery BMS Monitoring (5000+ Registers):** Auto-discovers individual battery packs (or monitors explicit serials) to expose per-pack SOC, voltage, current, temperature, cycle counts, cell voltages, and limits.
* **Write Safety & Read-Only Mode:** Serializes all dongle I/O to eliminate dropped responses, performs fresh read-modify-write on bitfield flags and time schedules, validates register bounds before writing, and offers an optional **Read-Only Mode** that exposes writable settings as sensors.
* **Optional Sub-Device Grouping:** Organizes entities into functional sub-devices (PV, Grid, EPS, Battery, etc.) nested under the inverter for cleaner Home Assistant device pages.
* **Redacted Diagnostics & Standalone CLI:** One-click Home Assistant Diagnostics export (automatically redacting host/IP and serial numbers) alongside the `luxmodbus-dump` CLI for register dumps and `--diff` setting comparisons.
* **Multi-Language UI:** Includes translations for English, German, Spanish, French, Italian, Dutch, Polish, and Portuguese.

### Core Capabilities

* **Full Entity Platforms:** Declaratively generated `sensor`, `binary_sensor`, `number`, `switch`, `select` (on-grid working mode, output priority, line mode, grid type), `time` (3 charge/discharge schedule slots per mode, plus optional 7-day schedule registers `500-723`), `button`, and `event` entities.
* **Derived & Diagnostic Sensors:** Combined solar output (live/daily/total), signed Battery Flow and Grid Flow sensors, decoded inverter status text, and a *Data Received* timestamp.
* **Actions (Services) & Blueprints:**
  * `lumen.start_charging` and `lumen.stop_charging` for timed AC charging with optional charge rate and SOC limit.
  * `lumen.sync_time` to sync the inverter clock locally without relying on LuxPower's cloud servers.
  * `lumen.read_register`, `lumen.write_register`, and `lumen.discover_sweep` for direct register access and exploration.
  * Included [automation](blueprints/automation/lumen_force_charge_to_soc.yaml) and [script](blueprints/script/lumen_force_charge.yaml) blueprints for force-charging workflows.
* **Full UI Options Flow:** Tune polling interval (2-600s), register block size (40 or 125), retry attempts, rated power, battery voltage class (12/24/48V), battery monitoring, read-only mode, sub-device grouping, 7-day schedules, and parallel group membership at any time.
* **Transient-Failure Resilience:** Automatic recovery backoff, heartbeat echo, corrupt hold-frame rejection, and cached-data grace periods keep entities stable across brief Wi-Fi or dongle hiccups.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Compatibility

<<<<<<< HEAD
1. Add this repository as a custom repository in Marketplace.
2. Install **Lumen - LuxPower Inverter** and restart Home Assistant.
3. Add the integration from **Settings -> Devices & Services** and select your connection mode (`client`, `server`, `modbus_tcp`, or `modbus_rtu`).
   Leave the dongle and inverter serial fields blank in `client`, `modbus_tcp`, or `modbus_rtu` mode to auto-detect them.
||||||| parent of 59e381a (chore(branding): build brand assets from PNGs and update README style)
1. Add this repository as a custom repository in HACS (category: *Integration*).
2. Install **Lumen - LuxPower Inverter** and restart Home Assistant.
3. Add the integration from **Settings -> Devices & Services** and select your connection mode (`client`, `server`, `modbus_tcp`, or `modbus_rtu`).
   Leave the dongle and inverter serial fields blank in `client`, `modbus_tcp`, or `modbus_rtu` mode to auto-detect them.
=======
### Home Assistant Versions

| Lumen Version | HA Version | Notes |
| --- | --- | --- |
| v0.0.1+ | 2024.12.0 Upwards | Minimum supported Home Assistant version (`hacs.json`). |

### Transports & Hardware

| Mode | Connection | Supported Hardware | Notes |
| --- | --- | --- | --- |
| `client` | TCP client (port 8000) | Unencrypted LuxPower Wi-Fi / LAN dongles | Recommended for standard dongles; supports serial auto-detection. |
| `server` | TCP server (dongle connects to HA) | Unencrypted LuxPower Wi-Fi / LAN dongles | Useful when the dongle initiates outbound connections to a local server. |
| `modbus_tcp` | Direct RS485 via Modbus TCP gateway | Waveshare, Elfin, USR, or similar RS485-to-Ethernet gateways | Bypasses the dongle completely; works alongside encrypted `E-WIFI ENC` / `E-LAN ENC` dongles. |
| `modbus_rtu` | Direct RS485 via USB serial | USB-to-RS485 adapters connected to the HA host | Direct serial connection; bypasses the dongle completely. |

> Encrypted `E-WIFI ENC` and `E-LAN ENC` dongles do not accept local TCP connections over port 8000.
> See [Encrypted Dongle Alternatives](docs/encrypted-dongle-alternatives.md) for local RS485 (`modbus_tcp` / `modbus_rtu`) and firmware options.
>>>>>>> 59e381a (chore(branding): build brand assets from PNGs and update README style)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Diagnostics & Bug Reports

When reporting a bug, a missing entity, or an unknown register, attaching a **Diagnostics** dump gives us everything needed to investigate without exposing your private details.

### 1. Download Diagnostics in Home Assistant

1. Go to **Settings -> Devices & Services** and select **Lumen**.
2. Click the three-dot menu next to your inverter entry and select **Download diagnostics**.
3. Save the downloaded `.json` file and attach it to your GitHub issue.

**What is included:** Coordinator health and poll counters, inverter model and firmware version, raw input/hold/battery register snapshots, and any undecoded registers seen by discovery.
**Privacy:** Your host/IP address, dongle serial, inverter serial, and unique ID are automatically redacted before the file is generated.

### 2. Optional: Scan for Undecoded Registers (`lumen.discover_sweep`)

If you are submitting a [Register Discovery Report](https://github.com/totaldebug/lumen/issues/new?labels=type%2Fregister-discovery&template=register_report.yml) for an unsupported inverter model or missing setting:

1. Open **Developer Tools -> Actions** in Home Assistant and run `lumen.discover_sweep` targeting your Lumen device.
2. Wait for the sweep to finish, then download **Diagnostics** as described above so the newly scanned registers are included.

You can also capture a redacted register dump or toggle-diff outside Home Assistant using the standalone CLI shipped with `luxmodbus`:

```bash
luxmodbus-dump --host <inverter-or-gateway-ip> --format markdown
```

### 3. Enable Debug Logging (For Connection or Write Issues)

If Lumen is failing to connect, dropping frames, or failing to write settings, please include a debug log alongside your diagnostics file:

1. Go to **Settings -> Devices & Services -> Lumen** and click **Enable debug logging**.
2. Reproduce the issue (wait 1-2 poll cycles or trigger the failing control).
3. Click **Disable debug logging** - Home Assistant will automatically download the filtered log file.

Alternatively, add this to `configuration.yaml` and restart Home Assistant:

```yaml
logger:
  logs:
    custom_components.lumen: debug
    luxmodbus: debug
```

Attach your diagnostics JSON (and debug log if applicable) to a [Bug Report](https://github.com/totaldebug/lumen/issues/new?labels=type%2Fbug&template=bug_report.yml) or [Register Report](https://github.com/totaldebug/lumen/issues/new?labels=type%2Fregister-discovery&template=register_report.yml).

### 4. Reporting an Unsupported Dongle

If your dongle cannot connect to Lumen yet (for example an encrypted `E-WIFI ENC` / `E-LAN ENC` dongle or a new hardware revision):

* First check [Encrypted Dongle Alternatives](docs/encrypted-dongle-alternatives.md) for immediate local workarounds (non-ENC firmware request or direct RS485 via `modbus_tcp` / `modbus_rtu`).
* If you want to help add support for your dongle, open an [issue](https://github.com/totaldebug/lumen/issues/new?labels=type%2Ffeature&template=feature_request.yml) and include:
  * **Dongle type and firmware version** (as shown in the LuxPowerView app or dongle web UI) and your **inverter model**.
  * **Port reachability** from your LAN (e.g. `nc -vz <dongle-ip> 8000` - note whether it connects, refuses, times out, or resets immediately).
  * **Connection attempt output** from `luxmodbus-dump --host <dongle-ip>` or Lumen's debug log when adding the integration.
  * **Whether the LuxPowerView app's Local Connect works** on your LAN (and if you are comfortable capturing traffic, a redacted `tcpdump` / Wireshark trace of the local handshake).
  Please redact your dongle/inverter serial numbers and any account credentials before posting publicly.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Development

This project uses [uv](https://docs.astral.sh/uv/) and [nox](https://nox.thea.codes/).
The `luxmodbus` library is consumed from a sibling checkout (`../luxmodbus`) during development.

```bash
git clone https://github.com/totaldebug/lumen.git
git clone https://github.com/totaldebug/luxmodbus.git
cd lumen
uv sync
uv run nox -s tests
```

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- ROADMAP -->
## Roadmap

See the [open issues](https://github.com/totaldebug/lumen/issues) and [feature requests](https://github.com/totaldebug/lumen/issues?q=is%3Aissue+is%3Aopen+label%3Atype%2Ffeature) for a full list of proposed features and known issues.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## Sponsor

My projects aren't possible without the support of the community, please consider donating a small amount to keep these projects alive.

[![Sponsor][sponsor-shield]][sponsor-url]

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- CONTRIBUTING -->
## Contributing

Contributions, register reports, and pull requests are welcome.
See the [Development](#development) section to set up a local environment, or submit a [Register Report](https://github.com/totaldebug/lumen/issues/new?labels=type%2Fregister-discovery&template=register_report.yml) to help expand inverter support.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- LICENSE -->
## License

[![MIT License][license-shield]][license-url]

* Copyright © [Total Debug](https://totaldebug.uk).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- CONTACT -->
## Contact

* [Discord](https://discord.gg/6fmekudc8Q)
* [Issues](https://github.com/totaldebug/lumen/issues)
* [Project Link](https://github.com/totaldebug/lumen)

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- ACKNOWLEDGMENTS -->
## Acknowledgments

Below is a list of projects and resources that inspired or informed Lumen.

* [LuxPython](https://github.com/guybw/LuxPython_DEV) for pioneering local LuxPower integration in Home Assistant.
* [lxp-bridge](https://github.com/celsworth/lxp-bridge) for protocol and register documentation.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

<!-- MARKDOWN LINKS & IMAGES -->
<!-- https://www.markdownguide.org/basic-syntax/#reference-style-links -->
[release-shield]: https://img.shields.io/github/v/release/totaldebug/lumen?color=ff7034&label=Release&sort=semver&style=flat-square
[release-url]: https://github.com/totaldebug/lumen/releases
[contributors-shield]: https://img.shields.io/github/contributors/totaldebug/lumen.svg?style=flat-square
[contributors-url]: https://github.com/totaldebug/lumen/graphs/contributors
[forks-shield]: https://img.shields.io/github/forks/totaldebug/lumen.svg?style=flat-square
[forks-url]: https://github.com/totaldebug/lumen/network/members
[stars-shield]: https://img.shields.io/github/stars/totaldebug/lumen.svg?style=flat-square
[stars-url]: https://github.com/totaldebug/lumen/stargazers
[issues-shield]: https://img.shields.io/github/issues/totaldebug/lumen.svg?style=flat-square
[issues-url]: https://github.com/totaldebug/lumen/issues
[license-shield]: https://img.shields.io/github/license/totaldebug/lumen.svg?style=flat-square
[license-url]: https://github.com/totaldebug/lumen/blob/main/LICENSE
[linkedin-shield]: https://img.shields.io/badge/-LinkedIn-black.svg?style=flat-square&logo=linkedin&colorB=555
[linkedin-url]: https://linkedin.com/in/marksie1988
[hacs-shield]: https://img.shields.io/badge/Open%20in-Marketplace-orange.svg?style=flat-square&logo=homeassistantcommunitystore&logoColor=white
[hacs-url]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=totaldebug&repository=lumen&category=integration
[my-hacs-shield]: https://img.shields.io/badge/Open%20in%20Home%20Assistant-Add%20to%20Marketplace-41BDF5.svg?style=flat-square&logo=homeassistant&logoColor=white

[gh-last-release-date]: https://img.shields.io/github/release-date/totaldebug/lumen?style=flat-square&label=Last%20Release%20Date&logo=github&logoColor=white
[gh-last-commit]: https://img.shields.io/github/last-commit/totaldebug/lumen.svg?style=flat-square&logo=github&label=Last%20Commit&logoColor=white

[codecov-shield]: https://img.shields.io/codecov/c/github/totaldebug/lumen?style=flat-square
[code-size]: https://img.shields.io/github/languages/code-size/totaldebug/lumen?style=flat-square

[sponsor-shield]: https://img.shields.io/badge/sponsor-000?style=flat-square&logo=githubsponsors&logoColor=red
[sponsor-url]: https://github.com/sponsors/marksie1988

[python-shield]: https://img.shields.io/badge/Python-3.13+-3776AB?style=flat-square&logo=python&logoColor=white
[python-url]: https://www.python.org/
[ha-shield]: https://img.shields.io/badge/Home%20Assistant-41BDF5?style=flat-square&logo=homeassistant&logoColor=white
[ha-url]: https://www.home-assistant.io/
[luxmodbus-shield]: https://img.shields.io/badge/luxmodbus-000?style=flat-square&logo=github&logoColor=white
[luxmodbus-url]: https://github.com/totaldebug/luxmodbus
