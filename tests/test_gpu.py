import pytest

import gpu


class FakePdh:
    """Each query is a number; a rate counter is valid only if time has passed since its previous collection."""

    def __init__(self):
        self.tick, self.queries, self.open, self.fail_open = 0, {}, set(), False

    def PdhOpenQueryW(self, a, b, ref):
        if self.fail_open:
            return 1
        ref._obj.value = len(self.queries) + 1
        self.queries[ref._obj.value] = []
        self.open.add(ref._obj.value)
        return 0

    def PdhAddEnglishCounterW(self, query, path, b, ref):
        ref._obj.value = query.value
        return 0

    def PdhCollectQueryData(self, query):
        self.queries[query.value].append(self.tick)
        return 0

    def PdhCloseQuery(self, query):
        self.open.discard(query.value)
        return 0


@pytest.fixture
def monitor(monkeypatch):
    pdh = FakePdh()
    monkeypatch.setattr(gpu, "_pdh", pdh)

    def array(self, handle):
        collected = pdh.queries[handle.value]
        value = 50.0 if len(collected) > 1 and collected[-1] > collected[-2] else 0.0
        return [("pid_7_luid_0x0_0x1_phys_0_eng_0_engtype_3D", value)]

    monkeypatch.setattr(gpu.GpuMonitor, "_array", array)
    return gpu.GpuMonitor(), pdh


def _sample(monitor, pdh):
    pdh.tick += 1
    return monitor.sample()[1]["gpu"]


def test_sample_has_no_gap_when_the_query_is_recreated(monitor):
    instance, pdh = monitor

    values = [_sample(instance, pdh) for _ in range(40)]

    assert values == [50.0] * 40
    assert len(pdh.queries) > 1 and len(pdh.open) <= 2


def test_sample_keeps_working_when_recreating_the_query_fails(monitor):
    instance, pdh = monitor
    pdh.fail_open = True

    assert [_sample(instance, pdh) for _ in range(20)] == [50.0] * 20
