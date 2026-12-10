"""Characterization-тест: новый parse_command должен совпадать по смыслу
со старым LEDHubGUI.process_voice_command на корпусе фраз.

Тест страхует рефакторинг: старый код остаётся источником истины, пока
UI не переехал на Qt.
"""

import pytest

pytest.importorskip("vosk")
pytest.importorskip("pyaudio")

import legacy_led_hub as led_hub  # noqa: E402
from ledhub.voice import nlu  # noqa: E402

NAMES = ["коридор", "спальня"]

PHRASES = [
    "включи свет",
    "выключи",
    "включи коридор",
    "выключи спальню",
    "включи первую",
    "выключи вторую",
    "яркость пятьдесят",
    "яркость 40",
    "яркость сто",
    "яркость минимум",
    "яркость ноль",
    "включи красный",
    "сделай синим",
    "в коридоре теплый свет",
    "коридор и спальня красным",
    "включи обе ленты зеленым",
    "погаси через десять секунд",
    "выключи через десять секунд",
    "затухание через две минуты",
    "выключись через 30 секунд",
    "переливайся",
    "мигай по кругу",
    "переливайся красным и синим",
    "включи переливание",
    "как дела",
    "просто болтаю",
    "коридор",
    "включи",
    "свет",
    "дай красный",
    "вруби вторую синим",
    "потуши через минуту",
]


# Намеренные расхождения со старым Tk-клиентом: его гейт не знает корней
# "затухан"/"затухн"/"потухн" и отбрасывает фразы, которые nlu.py разбирает.
KNOWN_DIVERGENCES = {
    "затухание через две минуты": {
        "brightness": None,
        "color": None,
        "fade": ((1, 2, 3), 120),
        "cycle": None,
    },
}


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Widget:
    def config(self, **_kwargs):
        pass


class FakeGUI(led_hub.LEDHubGUI):
    def __init__(self, names):
        self.strip_names = list(names)
        self.running = True
        self._last_voice_cmd_ts = 0.0
        self._voice_cmd_cooldown = 0.0
        self.target_var = Var(0)
        self.power_var = Var(False)
        self.brightness_var = Var(100)
        self.r_var = Var(1)
        self.g_var = Var(2)
        self.b_var = Var(3)
        self.lbl_voice_status = Widget()
        self.lbl_last_cmd = Widget()
        self.lbl_bright = Widget()
        self.calls = []
        self.logs = []

    # Заглушки побочных эффектов
    def log(self, message):
        self.logs.append(message)

    def cancel_voice_anim(self):
        pass

    def cancel_motion_anim(self):
        pass

    def send_power_state(self):
        self.calls.append(("power", self.power_var.get()))

    def update_states(self, **kwargs):
        self.calls.append(("brightness", self.brightness_var.get()))

    def apply_preset(self, rgb):
        self.calls.append(("color", tuple(rgb)))

    def start_voice_fade_out(self, rgb, duration_sec):
        self.power_var.set(True)
        self.calls.append(("fade", tuple(rgb), duration_sec))

    def start_voice_cycle(self, c1, c2, duration_sec):
        self.power_var.set(True)
        self.calls.append(("cycle", tuple(c1), tuple(c2), duration_sec))


def old_semantics(fake):
    result = {
        "brightness": None,
        "color": None,
        "fade": None,
        "cycle": None,
    }
    for call in fake.calls:
        if call[0] == "brightness":
            result["brightness"] = call[1]
        elif call[0] == "color":
            result["color"] = call[1]
        elif call[0] == "fade":
            result["fade"] = (call[1], call[2])
        elif call[0] == "cycle":
            result["cycle"] = (call[1], call[2], call[3])
    return result


def new_semantics(cmd):
    current = (1, 2, 3)
    result = {
        "brightness": None,
        "color": None,
        "fade": None,
        "cycle": None,
    }
    for action in cmd.actions:
        if action.kind == "brightness":
            result["brightness"] = action.params["value"]
        elif action.kind == "color":
            result["color"] = action.params["rgb"]
        elif action.kind == "fade":
            result["fade"] = (action.params["rgb"] or current, action.params["duration"])
        elif action.kind == "cycle":
            result["cycle"] = (action.params["c1"], action.params["c2"], action.params["duration"])
    return result


@pytest.mark.parametrize("phrase", PHRASES)
def test_new_parser_matches_old_behavior(phrase, monkeypatch):
    monkeypatch.setattr(led_hub, "debug_log", lambda *a, **k: None)
    fake = FakeGUI(NAMES)
    fake.process_voice_command(phrase)

    # Гейт и кулдаун остаются в слое приложения; здесь повторяем только гейт.
    if nlu.looks_like_voice_command(phrase, NAMES):
        cmd = nlu.parse_command(phrase, NAMES)
    else:
        cmd = nlu.VoiceCommand(phrase, nlu.normalize_text(phrase), 0, (), ())

    expected = KNOWN_DIVERGENCES.get(phrase)
    if expected is not None:
        # Известное расхождение: старый код отбрасывал фразу гейтом,
        # новый разбирает её. Фиксируем оба результата.
        assert old_semantics(fake) == {
            "brightness": None,
            "color": None,
            "fade": None,
            "cycle": None,
        }, f"phrase={phrase!r}"
        assert new_semantics(cmd) == expected, f"phrase={phrase!r}"
        return

    assert new_semantics(cmd) == old_semantics(fake), f"phrase={phrase!r}"

    old_off = fake.power_var.get() is False and any(c[0] == "power" for c in fake.calls)
    if cmd.actions and not cmd.actions[-1].kind in ("fade", "cycle"):
        assert (cmd.actions[-1].kind == "power_off") == old_off, phrase


def test_known_divergences_stay_real(monkeypatch):
    monkeypatch.setattr(led_hub, "debug_log", lambda *a, **k: None)
    for phrase in KNOWN_DIVERGENCES:
        assert phrase in PHRASES
        fake = FakeGUI(NAMES)
        fake.process_voice_command(phrase)
        assert not fake.looks_like_voice_command(phrase), phrase
        assert nlu.looks_like_voice_command(phrase, NAMES), phrase
