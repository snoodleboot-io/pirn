"""Pin the batched pitch autocorrelation and reshaped VAD against their original loops."""

from __future__ import annotations

import importlib.util
import unittest

import numpy as np

from pirn_signal.audio.pitch_estimator import PitchEstimator
from pirn_signal.audio.vad_detector import VADDetector


class _Reference:
    @staticmethod
    def vad(x: np.ndarray, threshold_db: float, frame_size: int) -> list[bool]:
        voiced: list[bool] = []
        threshold_linear = 10.0 ** (threshold_db / 20.0)
        for start in range(0, len(x), frame_size):
            frame = x[start : start + frame_size]
            voiced.append(float(np.sqrt(np.mean(frame**2))) >= threshold_linear)
        return voiced

    @staticmethod
    def pitch(mono: np.ndarray, sr: int, fmin: float, fmax: float) -> np.ndarray:
        from numpy.lib.stride_tricks import sliding_window_view

        frame_size, hop = 2048, 512
        frames = sliding_window_view(mono, frame_size)[::hop]
        f0: list[float] = []
        for frame in frames:
            ac = np.correlate(frame, frame, mode="full")[frame_size - 1 :]
            ac = ac / (ac[0] + 1e-10)
            min_lag = max(1, int(sr / fmax))
            max_lag = min(len(ac) - 1, int(sr / fmin))
            if min_lag >= max_lag:
                f0.append(0.0)
                continue
            peak = int(np.argmax(ac[min_lag:max_lag])) + min_lag
            f0.append(float(sr) / peak if peak > 0 else 0.0)
        return np.array(f0, dtype=np.float32)


class TestVADEnergyEquivalence(unittest.TestCase):
    def test_matches_reference_including_partial_tail_frame(self) -> None:
        rng = np.random.default_rng(0)
        for length in (0, 1, 5, 64, 100, 1000, 1023):
            x = (
                rng.standard_normal(length)
                * np.repeat(rng.random(max(1, length // 16 + 1)), 16)[:length]
            )
            for frame_size in (1, 7, 64, 512, 5000):
                for threshold_db in (-60.0, -20.0, -6.0, 0.0):
                    assert VADDetector._energy_vad(x, threshold_db, frame_size) == _Reference.vad(
                        x, threshold_db, frame_size
                    )

    def test_default_frame_size_and_return_type(self) -> None:
        x = np.ones(1200)
        result = VADDetector._energy_vad(x, -3.0)
        assert result == [True, True, True]
        assert all(type(v) is bool for v in result)


@unittest.skipIf(importlib.util.find_spec("librosa") is None, "librosa not installed")
class TestPitchAutocorrelationEquivalence(unittest.TestCase):
    def test_matches_reference_on_tones_and_noise(self) -> None:
        sr = 16000
        t = np.arange(sr // 2) / sr
        rng = np.random.default_rng(1)
        signals = [
            np.sin(2 * np.pi * 220.0 * t),
            np.sin(2 * np.pi * 150.0 * t) + 0.3 * np.sin(2 * np.pi * 300.0 * t),
            0.5 * rng.standard_normal(len(t)),
            np.zeros(len(t)),
        ]
        for signal in signals:
            actual = PitchEstimator._estimate_pitch_autocorrelation(signal, sr, 60.0, 500.0)
            expected = _Reference.pitch(signal, sr, 60.0, 500.0)
            assert actual.dtype == np.float32
            np.testing.assert_array_equal(actual, expected)

    def test_blocking_does_not_change_estimates(self) -> None:
        sr = 16000
        t = np.arange(sr // 2) / sr
        signal = np.sin(2 * np.pi * 200.0 * t)
        whole = PitchEstimator._estimate_pitch_autocorrelation(signal, sr, 60.0, 500.0)
        original = PitchEstimator._block_elements
        try:
            PitchEstimator._block_elements = 1
            blocked = PitchEstimator._estimate_pitch_autocorrelation(signal, sr, 60.0, 500.0)
        finally:
            PitchEstimator._block_elements = original
        np.testing.assert_array_equal(blocked, whole)

    def test_degenerate_lag_window_yields_zeros(self) -> None:
        signal = np.sin(np.linspace(0, 100, 4096))
        out = PitchEstimator._estimate_pitch_autocorrelation(signal, 1000, 400.0, 500.0)
        assert out.dtype == np.float32
        assert not out.any()
