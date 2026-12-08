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
    cmd = nlu.parse_command("включи первую красным", ["коридор", "спальня"])
    app.apply_voice(cmd)
    assert sender.commands == ["1 on", "1 rgb 255 0 0"]


def test_voice_command_both_strips():
    app, sender = make_app()
    cmd = nlu.parse_command("коридор и спальня синим", ["коридор", "спальня"])
    app.apply_voice(cmd)
    assert sender.commands == ["1 rgb 0 0 255", "2 rgb 0 0 255"]


def test_status_event_updates_online():
    app, _ = make_app()
    app.handle_event(BoardEvent("status", strip1_online=True, strip2_online=False))
    assert app.online.as_list() == [True, False]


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
    cmd = nlu.parse_command("затухни через 2 секунды", ["коридор", "спальня"])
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
    cmd = nlu.parse_command("перелив", ["коридор", "спальня"])
    assert [action.kind for action in cmd.actions] == ["cycle"]
    app.apply_voice(cmd, animation_handler=lambda _target, action: calls.append(action.kind) or True)
    assert calls == ["cycle"]
    assert sender.commands == []


def test_snapshot_keeps_ble_names():
    config = AppConfig(ble_names={"e4:98:bb:79:65:17": "Спальня"})
    app, _ = make_app(config)
    assert app.snapshot().ble_names == {"e4:98:bb:79:65:17": "Спальня"}
