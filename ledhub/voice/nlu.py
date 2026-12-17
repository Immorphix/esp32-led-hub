"""Чистый разбор голосовых команд.

Никаких зависимостей от Tk, serial, потоков и файлов: только текст на входе,
намерение на выходе. Всё, что делает приложение (питание, цвет, анимации),
описывается действиями ``Action`` и исполняется слоем приложения.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

RGB = tuple[int, int, int]

COLOR_ENTRIES: tuple[tuple[str, str, RGB], ...] = (
    ("красн", "красный", (255, 0, 0)),
    ("зелен", "зелёный", (0, 255, 0)),
    ("син", "синий", (0, 0, 255)),
    ("желт", "жёлтый", (255, 255, 0)),
    ("фиолетов", "фиолетовый", (180, 0, 255)),
    ("оранжев", "оранжевый", (255, 85, 0)),
    ("бел", "белый", (255, 255, 255)),
    ("тепл", "тёплый", (255, 190, 110)),
    ("холодн", "холодный", (190, 220, 255)),
)

ON_ROOTS = ("включ", "вруб", "зажг", "дай")
OFF_ROOTS = ("выключ", "выруб", "погаси", "гаси", "отключ", "туш", "потуш")
FADE_ROOTS = ("потухн", "затухн", "затухан", "погасн")
CYCLE_ROOTS = ("перелив", "мига")

# Слова, из-за которых фраза вообще считается командой, а не фоном.
GATE_ROOTS = (
    "включ", "выключ", "вруб", "выруб", "зажг", "погас", "гас",
    "отключ", "туш", "потуш", "ярк", "свет", "цвет", "перелив", "мига",
    "потухн", "затухн", "затухан", "сделай", "дай",
)

NUMBER_WORDS: dict[str, int] = {
    "десять": 10, "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80,
    "девяносто": 90, "сто": 100, "полную": 100, "минимум": 5,
    "один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
    "ноль": 0, "нуль": 0,
}

DURATION_WORDS: dict[str, int] = {
    "один": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50,
    "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
}

CYCLE_DURATION_SEC = 10
DEFAULT_FADE_SEC = 60
WARM_COLOR: RGB = (255, 190, 110)
WHITE: RGB = (255, 255, 255)


@dataclass(frozen=True)
class Action:
    """Одно исполняемое действие приложения."""

    kind: str  # power_on | power_off | brightness | color | fade | cycle
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class VoiceCommand:
    text: str
    normalized: str
    target: int  # 0 = обе ленты, 1..N = конкретная
    matched_strips: tuple[int, ...]
    actions: tuple[Action, ...]

    @property
    def is_empty(self) -> bool:
        return not self.actions


def normalize_text(value: str) -> str:
    """Нижний регистр, без знаков препинания, ё -> е."""
    value = value.lower().replace("ё", "е")
    value = re.sub(r"[^a-zа-я0-9 ]+", " ", value)
    return " ".join(value.split())


def has_root(text: str, roots: Sequence[str]) -> bool:
    """True, если хотя бы одно слово начинается с одного из корней."""
    words = text.split()
    return any(word.startswith(root) for word in words for root in roots)


def word_stem(word: str) -> str:
    """Отбрасывает типичные русские окончания, чтобы ловить падежи."""
    endings = (
        "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
        "ых", "их", "ым", "им", "ою", "ею",
        "ов", "ев", "ей", "ой", "ый", "ий", "ая", "яя", "ое", "ее",
        "ые", "ие", "ую", "юю", "ом", "ем", "ах", "ях", "ам", "ям",
        "а", "я", "ы", "и", "о", "е", "у", "ю", "ь",
    )
    for ending in endings:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def name_matches(name: str, text: str) -> bool:
    """True, если в тексте есть название ленты с учётом падежей."""
    name_norm = normalize_text(name)
    if not name_norm:
        return False
    text_stems = {word_stem(word) for word in text.split()}
    checked = False
    for word in name_norm.split():
        if len(word) < 2:
            continue
        checked = True
        if word_stem(word) not in text_stems:
            return False
    return checked


def colors_in(text: str) -> list[tuple[str, RGB]]:
    """Список (имя, RGB) для цветов, найденных в тексте по корням слов."""
    stems = {word_stem(word) for word in normalize_text(text).split()}
    return [(name, rgb) for stem, name, rgb in COLOR_ENTRIES if stem in stems]


def looks_like_voice_command(text: str, strip_names: Sequence[str], partial: bool = False) -> bool:
    """Быстрая проверка, что в тексте есть команда или имя ленты.

    Цвет сам по себе командой не считается: он учитывается через корни команд.
    """
    norm = normalize_text(text)
    if not norm:
        return False
    if any(name_matches(name, norm) for name in strip_names):
        return True
    if not has_root(norm, GATE_ROOTS):
        return False
    # Односложные частичные фразы ("включи") ждём до финального результата.
    if partial and len(norm.split()) < 2:
        return False
    return True


def _find_brightness(words: Sequence[str]) -> int | None:
    for word in words:
        if word in NUMBER_WORDS:
            return NUMBER_WORDS[word]
        if word.isdigit() and 0 <= int(word) <= 100:
            return int(word)
    return None


def _find_duration(words: set[str], norm: str) -> int:
    duration = 0
    for word, value in DURATION_WORDS.items():
        if word in words:
            duration = value
            break
    if duration == 0:
        for word in words:
            if word.isdigit() and 1 <= int(word) <= 3600:
                duration = int(word)
                break
    if duration == 0:
        duration = 1  # "через секунду/минуту"
    if has_root(norm, ("минут",)):
        duration *= 60
    return duration


def parse_command(text: str, strip_names: Sequence[str]) -> VoiceCommand:
    """Разбирает фразу в набор действий. Пустой результат = игнор."""
    norm = normalize_text(text.lower())
    words = set(norm.split())

    turn_on = has_root(norm, ON_ROOTS)
    turn_off = has_root(norm, OFF_ROOTS)

    # Затухание/переливание определяем заранее: "погаснет через 10 секунд"
    # не должно сработать как обычное выключение.
    is_fade = has_root(norm, FADE_ROOTS)
    if "выключись через" in norm:
        is_fade = True
    if turn_off and has_root(norm, ("через",)):
        is_fade = True
    is_cycle = has_root(norm, CYCLE_ROOTS)
    if "по кругу" in norm or "плавно меняет" in norm:
        is_cycle = True
    if is_fade:
        turn_off = False

    matched = tuple(
        index for index, name in enumerate(strip_names, start=1)
        if name_matches(name, norm)
    )
    if matched:
        target = 0 if len(matched) > 1 else matched[0]
    elif has_root(norm, ("перв",)):
        target = 1
    elif has_root(norm, ("втор",)):
        target = 2
    else:
        target = 0

    brightness = _find_brightness(norm.split())
    if is_fade or is_cycle:
        # В командах про затухание/переливание число — это длительность, а не яркость.
        brightness = None

    colors = colors_in(norm)
    color_name, color = colors[0] if colors else ("", None)

    duration = _find_duration(words, norm) if (is_fade or is_cycle) else 0

    actions: list[Action] = []

    if turn_off:
        actions.append(Action("power_off"))
        return VoiceCommand(text, norm, target, matched, tuple(actions))

    if turn_on:
        actions.append(Action("power_on"))

    if brightness is not None:
        if brightness <= 0:
            actions.append(Action("power_off"))
            return VoiceCommand(text, norm, target, matched, tuple(actions))
        actions.append(Action("brightness", {"value": brightness, "power": True}))

    if is_fade:
        actions.append(Action(
            "fade",
            {"rgb": color, "name": color_name or "текущий", "duration": duration or DEFAULT_FADE_SEC},
        ))
        return VoiceCommand(text, norm, target, matched, tuple(actions))

    if is_cycle:
        c1 = color or WARM_COLOR
        c2 = WHITE
        for _, rgb in colors:
            if rgb != c1:
                c2 = rgb
                break
        has_explicit_duration = any(
            word in DURATION_WORDS or (word.isdigit() and 1 <= int(word) <= 3600)
            for word in norm.split()
        )
        cycle_duration = duration if has_explicit_duration else CYCLE_DURATION_SEC
        actions.append(Action("cycle", {"c1": c1, "c2": c2, "duration": cycle_duration}))
        return VoiceCommand(text, norm, target, matched, tuple(actions))

    if color is not None:
        actions.append(Action("color", {"rgb": color, "name": color_name}))

    return VoiceCommand(text, norm, target, matched, tuple(actions))
