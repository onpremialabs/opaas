"""Block A says when it has no time to first token."""

from opaas.bench.suites.performance import PerformanceSuite

from .conftest import FakeBackend

OPTIONS = {"concurrency": [1, 4], "prompt_words": [32], "max_tokens": 8,
           "warmup_requests": 0, "idle_seconds": 0}


class SilentStream(FakeBackend):
    """Completes every request without ever sending a token of the answer."""

    def generate(self, *args, **kwargs):
        result = super().generate(*args, **kwargs)
        result.ttft_s = None
        return result


def _limitations(backend):
    backend.load("fake/model-1b", {})
    return PerformanceSuite(OPTIONS).evaluate(backend)[1]


def test_a_missing_ttft_is_declared_with_the_queueing_check_it_silences():
    said = " ".join(_limitations(SilentStream()))
    assert "TTFT was not measured" in said and "queues requests was not checked" in said


def test_a_measured_ttft_declares_nothing_about_it():
    assert not any("TTFT was not measured" in line for line in _limitations(FakeBackend()))
