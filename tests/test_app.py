"""Тесты слоя приложения: команды, голос, события, ночной сценарий."""

from ledhub.app import LedHubApp
from ledhub.config import AppConfig, NightScene, Scenarios
from ledhub.hardware.protocol import BoardEvent
from ledhub.voice import nlu


class FakeSender:
    def __init__(self):
        self.commands: list[str] = []

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True


def make_app(config: AppConfig | None = None) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    return LedHubApp(sender, config), sender


def test_power_commands():
    app, sender = make_app()
    app.set_power(1, True)
    app.set_power(0, False)
    assert sender.commands == ["1 on", "1 off", "2 off"]
    assert app.strips[0].power is False


def test_legacy_all_strips_color_and_brightness_use_strip_prefixes():
    app, sender = make_app()
    app.set_color(0, (1, 2, 3))
    app.set_brightness(0, 40)
    assert sender.commands == [
        "1 rgb 1 2 3",
        "2 rgb 1 2 3",
        "1 bri 40",
        "2 bri 40",
    ]


def test_color_sends_base_rgb():
    app, sender = make_app()
    app.strips[1] = app.strips[1].with_bright(50)
    app.set_color(2, (255, 100, 0))
    assert sender.commands == ["2 rgb 255 100 0"]


def test_brightness_sends_bri():
    app, sender = make_app()
    app.set_brightness(1, 40)
    assert sender.commands == ["1 bri 40"]
    assert app.strips[0].bright == 40


def test_brightness_is_clamped():
    app, sender = make_app()
    app.set_brightness(1, 500)
    assert app.strips[0].bright == 100
    app.set_brightness(1, -10)
    assert app.strips[0].bright == 0


def test_voice_command_routes_to_strip():
    app, sender = make_app()
    cmd = nlu.parse_command("включи первую красным", ["зал", "кухня"])
    app.apply_voice(cmd)
    assert sender.commands == ["1 on", "1 rgb 255 0 0"]


def test_voice_command_both_strips():
    app, sender = make_app()
    cmd = nlu.parse_command("зал и кухня синим", ["зал", "кухня"])
    app.apply_voice(cmd)
    assert sender.commands == ["1 rgb 0 0 255", "2 rgb 0 0 255"]


def test_status_event_updates_online():
    app, _ = make_app()
    app.handle_event(BoardEvent("status", strip1_online=True, strip2_online=False))
    assert [app.online.strip1, app.online.strip2] == [True, False]


def test_button_events_update_power():
    app, _ = make_app()
    app.handle_event(BoardEvent("button_off"))
    assert all(not state.power for state in app.strips)
    app.handle_event(BoardEvent("button_on"))
    assert all(state.power for state in app.strips)


def test_night_action_window():
    config = AppConfig(scenarios=Scenarios(night=NightScene(target=0, start="23:00", end="07:00")))
    app, sender = make_app(config)
    action = app.night_action("23:30")
    assert action is not None
    app.apply_night(action)
    assert sender.commands == [
        "1 on", "1 bri 5", "1 rgb 255 40 0",
        "2 on", "2 bri 5", "2 rgb 255 40 0",
    ]
    assert app.night_action("12:00") is None


def test_snapshot_keeps_state():
    app, _ = make_app()
    app.set_color(1, (10, 20, 30))
    snapshot = app.snapshot()
    assert snapshot.strip_states[0]["r"] == 10
    assert snapshot.strip_names == app.config.strip_names


def test_voice_animations_go_to_handler():
    app, sender = make_app()
    calls = []
    cmd = nlu.parse_command("затухни через 2 секунды", ["зал", "кухня"])
    assert [action.kind for action in cmd.actions] == ["fade"]
    app.apply_voice(
        cmd,
        animation_handler=lambda target, action: calls.append((target, action)) or True,
    )
    assert calls and calls[0][0] == 0
    assert calls[0][1].kind == "fade"
    assert sender.commands == []


def test_voice_cycle_goes_to_handler():
    app, sender = make_app()
    calls = []
    cmd = nlu.parse_command("перелив", ["зал", "кухня"])
    assert [action.kind for action in cmd.actions] == ["cycle"]
    app.apply_voice(cmd, animation_handler=lambda _target, action: calls.append(action.kind) or True)
    assert calls == ["cycle"]
    assert sender.commands == []


def test_snapshot_keeps_ble_names():
    config = AppConfig(ble_names={"aa:bb:cc:dd:ee:01": "Тест"})
    app, _ = make_app(config)
    assert app.snapshot().ble_names == {"aa:bb:cc:dd:ee:01": "Тест"}


def sample_nodes() -> list[dict]:
    return [
        {
            "id": 1,
            "mac": "AA:AA:AA:AA:AA:01",
            "online": True,
            "strips": [
                {
                    "id": 1,
                    "ble": True,
                    "bleMac": "AA:BB:CC:DD:EE:01",
                    "power": True,
                    "bright": 40,
                    "r": 10,
                    "g": 20,
                    "b": 30,
                },
                {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
            ],
        },
        {
            "id": 2,
            "mac": "AA:AA:AA:AA:AA:02",
            "online": False,
            "strips": [
                {"id": 1, "ble": True, "bleMac": "AA:BB:CC:DD:EE:02"},
                {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
            ],
        },
    ]


def test_update_nodes_builds_slots_and_prefix():
    app, _sender = make_app()
    app.update_nodes(sample_nodes())
    assert [(slot.node, slot.strip) for slot in app.slots] == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert app.slots[0].mac == "aa:bb:cc:dd:ee:01"
    assert app.slots[0].online is True
    assert app.slots[2].online is False
    assert app.target_prefix(1) == "node 1 1 "
    assert app.target_prefix(2) == "node 1 2 "
    assert app.target_prefix(0) == ""


def test_strip_target_commands():
    app, sender = make_app()
    app.update_nodes(sample_nodes())
    app.set_power(1, True)
    app.set_color(2, (1, 2, 3))
    app.set_brightness(3, 55)
    assert sender.commands == [
        "node 1 1 on",
        "node 1 2 rgb 1 2 3",
        "node 2 1 bri 55",
    ]


def test_all_strips_use_broadcast_command():
    app, sender = make_app()
    app.update_nodes(sample_nodes())
    app.set_power(0, False)
    # Одна общая команда шлюзу (broadcast всем узлам) вместо четырёх послотных.
    assert sender.commands == ["off"]
    assert all(slot.power is False for slot in app.slots)
    assert all(state.power is False for state in app.strips)


def test_all_strips_broadcast_color_and_brightness():
    app, sender = make_app()
    app.update_nodes(sample_nodes())
    app.set_color(0, (1, 2, 3))
    app.set_brightness(0, 55)
    assert sender.commands == ["rgb 1 2 3", "bri 55"]
    assert all((slot.rgb, slot.bright) == ((1, 2, 3), 55) for slot in app.slots)


def test_voice_all_strips_uses_broadcast_commands():
    app, sender = make_app()
    app.update_nodes(sample_nodes())
    cmd = nlu.parse_command("включи всё синим", ["зал", "кухня"])
    assert app.apply_voice(cmd) is True
    assert sender.commands == ["on", "rgb 0 0 255"]
    assert all(slot.power is True and slot.rgb == (0, 0, 255) for slot in app.slots)


def test_update_nodes_restores_target_by_mac():
    config = AppConfig(target_mac="aa:bb:cc:dd:ee:02")
    app, _ = make_app(config)
    app.update_nodes(sample_nodes())
    assert app.config.target == 3


def test_slot_state_comes_from_json():
    app, _ = make_app()
    app.update_nodes(sample_nodes())
    state = app.slot_state(1)
    assert state.power is True
    assert state.bright == 40
    assert state.rgb == (10, 20, 30)


def test_update_nodes_four_strips_per_node():
    app, sender = make_app()
    app.update_nodes(
        [
            {
                "id": 1,
                "mac": "AA:AA:AA:AA:AA:01",
                "online": True,
                "strips": [
                    {
                        "id": 1,
                        "ble": True,
                        "bleMac": "AA:BB:CC:DD:EE:01",
                        "power": True,
                        "bright": 40,
                        "r": 10,
                        "g": 20,
                        "b": 30,
                    },
                    {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
                    {"id": 3, "ble": False, "bleMac": "00:00:00:00:00:00"},
                    {"id": 4, "ble": False, "bleMac": "00:00:00:00:00:00"},
                ],
            }
        ]
    )
    assert [(slot.node, slot.strip) for slot in app.slots] == [
        (1, 1),
        (1, 2),
        (1, 3),
        (1, 4),
    ]
    assert app.target_prefix(4) == "node 1 4 "
    app.set_power(0, True)
    assert sender.commands == ["on"]
    assert all(slot.power is True for slot in app.slots)


def test_snapshot_keeps_all_four_strip_states():
    app, sender = make_app()
    app.update_nodes(
        [
            {
                "id": 1,
                "mac": "AA:AA:AA:AA:AA:01",
                "online": True,
                "strips": [
                    {"id": i, "ble": False, "bleMac": "00:00:00:00:00:00"}
                    for i in (1, 2, 3, 4)
                ],
            }
        ]
    )
    app.set_brightness(3, 55)
    snap = app.snapshot()
    assert len(snap.strip_states) == 4
    assert snap.strip_states[2]["bright"] == 55
    assert sender.commands[-1] == f"{app.target_prefix(3)}bri 55"


def test_fade_and_cycle_fallbacks_use_target_strip_color():
    app, sender = make_app()
    app.update_nodes(
        [
            {
                "id": 1,
                "online": True,
                "strips": [
                    {"id": 1, "ble": False, "bleMac": "00:00:00:00:00:00"},
                    {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
                    {
                        "id": 3,
                        "ble": False,
                        "bleMac": "00:00:00:00:00:00",
                        "r": 10,
                        "g": 20,
                        "b": 30,
                    },
                    {"id": 4, "ble": False, "bleMac": "00:00:00:00:00:00"},
                ],
            }
        ]
    )
    app.apply_voice(
        nlu.VoiceCommand(
            "затухни", "затухни", 3, (), (nlu.Action("fade", {"duration": 5}),)
        )
    )
    assert sender.commands == ["node 1 3 on", "node 1 3 rgb 10 20 30"]
    sender.commands.clear()
    app.apply_voice(
        nlu.VoiceCommand(
            "перелив", "перелив", 3, (), (nlu.Action("cycle", {"duration": 5}),)
        )
    )
    assert sender.commands == ["node 1 3 on", "node 1 3 rgb 10 20 30"]
