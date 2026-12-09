# Lumen - Logo Assets

The Lumen mark combines a cyan **L** frame with a glowing amber light beam - representing solar energy, illumination, and the project's register-discovery theme (shining light on the unknown).

## Colours

- Panel / background: `#0e1419`
- Frame (cyan): `#4fd1c5` (gradient `#5fe0d2 -> #2bb3a6`)
- Core / signature accent (photon amber): `#ffb627` (gradient `#ffd06b -> #e8920c`)
- Text (dark bg): `#e8eef2` / subtitle `#9fb0bd`

## Files

| File | Use |
| --- | --- |
| `lumen-icon-dark.psd` / `lumen-icon-dark.png` | Square app/integration icon source (512x512) |
| `lumen-wordmark-dark.psd` / `lumen-wordmark-dark.png` | Horizontal wordmark + subtitle for dark backgrounds (900x260) |
| `lumen-wordmark-light.psd` / `lumen-wordmark-light.png` | Horizontal wordmark + subtitle for light backgrounds (900x260) |
| `assets/icon.png`, `assets/icon@2x.png` | 256 / 512px - Home Assistant brands convention |
| `assets/icon-{48,64,128,256,512}.png` | Favicon / various raster sizes |
| `assets/logo.png`, `assets/logo@2x.png` | Wordmark raster for dark backgrounds (900x260 / 1800x520) |
| `assets/logo-light.png` | Wordmark raster for light backgrounds (900x260) |
| `custom_components/lumen/brand/*.png` | Local Home Assistant integration brand assets (`icon.png`, `icon@2x.png`, `logo.png`, `logo@2x.png`, `dark_logo.png`, `dark_logo@2x.png`) |
| `build_assets.py` | Regenerate all PNGs in `assets/` and `custom_components/lumen/brand/` using Pillow |

## Rebuilding Assets

Run the build script from anywhere in the repository using the project's dev environment:

```bash
uv run python assets/branding/build_assets.py
```

## Home Assistant Brands

Lumen ships local brand images under `custom_components/lumen/brand/` for Home Assistant's built-in custom integration branding support.
The same `icon.png` / `icon@2x.png` and `logo.png` / `logo@2x.png` outputs in `assets/` can also be submitted to the `home-assistant/brands` repository under `custom_integrations/lumen/`.
