from __future__ import annotations

from pathlib import Path


FIRMWARE_DIR = Path(__file__).resolve().parent.parent / "firmware"


def test_firmware_headers_and_sketches_stay_synced() -> None:
    common_hpp = (FIRMWARE_DIR / "common" / "blindturn_core.hpp").read_text(encoding="utf-8")
    node_a_hpp = (FIRMWARE_DIR / "node_a" / "blindturn_core.hpp").read_text(encoding="utf-8")
    node_b_hpp = (FIRMWARE_DIR / "node_b" / "blindturn_core.hpp").read_text(encoding="utf-8")

    assert node_a_hpp == common_hpp
    assert node_b_hpp == common_hpp

    node_a_ino = (FIRMWARE_DIR / "node_a" / "node_a.ino").read_text(encoding="utf-8")
    node_b_ino = (FIRMWARE_DIR / "node_b" / "node_b.ino").read_text(encoding="utf-8")
    assert node_a_ino == node_b_ino

    cfg_a = (FIRMWARE_DIR / "node_a" / "config.h").read_text(encoding="utf-8")
    cfg_b = (FIRMWARE_DIR / "node_b" / "config.h").read_text(encoding="utf-8")
    assert "#define NODE_ID 0" in cfg_a
    assert "#define NODE_ID 1" in cfg_b
