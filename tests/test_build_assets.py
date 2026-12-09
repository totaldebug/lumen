"""Tests for assets/branding/build_assets.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from PIL import Image

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "assets" / "branding" / "build_assets.py"


def _load_build_assets() -> ModuleType:
    """Load the build_assets script as a module."""
    spec = importlib.util.spec_from_file_location("build_assets", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_assets_generates_icons_wordmarks_and_brand_files(tmp_path: Path) -> None:
    """build_assets produces all expected raster sizes and HA brand files."""
    module = _load_build_assets()

    branding_dir = tmp_path / "branding"
    brand_dir = tmp_path / "custom_components" / "lumen" / "brand"
    branding_dir.mkdir(parents=True)

    Image.new("RGBA", (512, 512), (14, 20, 25, 255)).save(branding_dir / "lumen-icon-dark.png")
    Image.new("RGBA", (900, 260), (14, 20, 25, 255)).save(branding_dir / "lumen-wordmark-dark.png")
    Image.new("RGBA", (900, 260), (245, 247, 250, 255)).save(branding_dir / "lumen-wordmark-light.png")

    module.build_assets(branding_dir=branding_dir, brand_dir=brand_dir)

    out_dir = branding_dir / "assets"
    expected_assets = {
        "icon-48.png": (48, 48),
        "icon-64.png": (64, 64),
        "icon-128.png": (128, 128),
        "icon-256.png": (256, 256),
        "icon-512.png": (512, 512),
        "icon.png": (256, 256),
        "icon@2x.png": (512, 512),
        "logo.png": (900, 260),
        "logo@2x.png": (1800, 520),
        "logo-light.png": (900, 260),
    }
    for filename, expected_size in expected_assets.items():
        path = out_dir / filename
        assert path.exists(), f"Missing {path}"
        with Image.open(path) as img:
            assert img.size == expected_size
            assert img.mode == "RGBA"

    expected_brand = {
        "icon.png": (256, 256),
        "icon@2x.png": (512, 512),
        "logo.png": (450, 130),
        "logo@2x.png": (900, 260),
        "dark_logo.png": (450, 130),
        "dark_logo@2x.png": (900, 260),
    }
    for filename, expected_size in expected_brand.items():
        path = brand_dir / filename
        assert path.exists(), f"Missing {path}"
        with Image.open(path) as img:
            assert img.size == expected_size
            assert img.mode == "RGBA"

    assert (brand_dir / "logo.png").read_bytes() != (brand_dir / "dark_logo.png").read_bytes()
    assert (brand_dir / "logo.png").read_bytes() != (brand_dir / "logo@2x.png").read_bytes()
    assert (brand_dir / "dark_logo.png").read_bytes() != (brand_dir / "dark_logo@2x.png").read_bytes()


def test_build_assets_works_without_wordmarks(tmp_path: Path) -> None:
    """build_assets succeeds when only lumen-icon-dark.png is present."""
    module = _load_build_assets()

    branding_dir = tmp_path / "branding"
    brand_dir = tmp_path / "brand"
    branding_dir.mkdir(parents=True)

    Image.new("RGB", (512, 512), (14, 20, 25)).save(branding_dir / "lumen-icon-dark.png")

    module.build_assets(branding_dir=branding_dir, brand_dir=brand_dir)

    assert (branding_dir / "assets" / "icon.png").exists()
    assert not (branding_dir / "assets" / "logo.png").exists()
    assert not (brand_dir / "dark_logo.png").exists()
    assert not (brand_dir / "dark_logo@2x.png").exists()
    with Image.open(brand_dir / "logo.png") as img:
        assert img.size == (256, 256)
        assert img.mode == "RGBA"
    with Image.open(brand_dir / "logo@2x.png") as img:
        assert img.size == (512, 512)
        assert img.mode == "RGBA"
