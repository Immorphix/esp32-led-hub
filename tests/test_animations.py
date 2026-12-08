"""Тесты кадров анимаций без Qt и serial."""

from ledhub.domain import animations


def test_fade_out_frames_end_with_off():
    frames = list(animations.fade_out_frames(1.0))
    assert len(frames) == 10
    assert frames[0].bright == 90
    assert frames[-2].bright == 10
    assert frames[-1] == animations.Frame(bright=0, power=False)


def test_cycle_frames_is_infinite_and_interpolates():
    gen = animations.cycle_frames((0, 0, 0), (100, 100, 100), 1.0)
    frames = [next(gen) for _ in range(12)]
    assert len(frames) == 12
    assert all(f.rgb is not None and f.bright is None and f.power is None for f in frames)
    assert frames[0].rgb == (50, 50, 50)
    assert frames[2].rgb[0] > 90
    assert frames[7].rgb[0] < 10
    assert frames[10].rgb == frames[0].rgb


def test_motion_frames_phases_and_final_off():
    frames = list(animations.motion_frames(10, 2, (255, 0, 0), 4, (0, 0, 255)))
    assert len(frames) == 101
    assert frames[0].strip1.rgb == (255, 255, 255)
    assert frames[20].strip1.rgb == (255, 0, 0)
    assert frames[0].strip2 == animations.Frame(
        rgb=(255, 255, 255), bright=100, power=True
    )
    assert frames[-1].strip1.power is False
    assert frames[-1].strip2.power is False
    assert 0 < frames[60].strip1.bright < 100
    assert frames[60].strip1.bright > frames[99].strip1.bright


def test_motion_zero_phase_starts_with_color():
    frames = list(animations.motion_frames(1, 0, (1, 2, 3), 0, (4, 5, 6)))
    assert frames[0].strip1 == animations.Frame(rgb=(1, 2, 3), bright=100, power=True)
    assert frames[0].strip2 == animations.Frame(rgb=(4, 5, 6), bright=100, power=True)