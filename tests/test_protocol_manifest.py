"""Контракт прошивка↔приложение: docs/protocol_manifest.json в синхроне с C++ заголовками."""

from __future__ import annotations

from tools import gen_protocol_manifest as gpm


def test_protocol_manifest_in_sync():
    manifest = gpm.build_manifest()
    assert gpm.MANIFEST_PATH.exists(), "docs/protocol_manifest.json отсутствует"
    assert gpm.MANIFEST_PATH.read_text(encoding="utf-8") == gpm.dump_manifest(manifest)


def test_protocol_manifest_core_contract():
    manifest = gpm.build_manifest()
    assert manifest["proto_version"] == 4
    assert manifest["strip_count"] == 4
    assert manifest["espnow_max_nodes"] == 8
    assert manifest["frame"] == {
        "header_size": 6,
        "max_payload": 64,
        "crc_size": 2,
        "crc16_ccitt_check_123456789": 0x29B1,
    }
    assert manifest["msg_types"]["Hello"] == 1
    assert manifest["msg_types"]["OtaAck"] == 12
    assert manifest["cmd_kinds"]["Power"] == 1
    assert manifest["payload_sizes"] == {
        "BleDevicePayload": 31,
        "CommandPayload": 7,
        "OtaBeginPayload": 36,
        "SetMacPayload": 7,
        "StatusPayload": 52,
        "WireStrip": 12,
    }
