import json
import threading

import pytest

import context


class Stop(Exception):
    pass


@pytest.fixture
def ctx():
    instance = context.Context.__new__(context.Context)  # no background threads
    instance.autostart, instance.gpus, instance.signatures, instance._pending = {}, [], {}, set()
    instance._failed, instance._lock = {}, threading.Lock()
    return instance


def _run_worker(ctx, monkeypatch, powershell, rounds=1):
    ticks = []

    def sleep(_):
        ticks.append(1)
        if len(ticks) > rounds:
            raise Stop

    monkeypatch.setattr(context.time, "sleep", sleep)
    monkeypatch.setattr(context, "_powershell", powershell)
    with pytest.raises(Stop):
        ctx._signature_worker()


def _fail(*a, **k):
    raise OSError("powershell did not start")


def test_signature_failure_is_not_remembered_as_unknown(ctx, monkeypatch):
    ctx._pending.add("a.exe")

    _run_worker(ctx, monkeypatch, _fail)

    assert ctx.signatures == {}


def test_signature_failure_is_retried_only_after_a_pause(ctx, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(context.time, "time", lambda: now[0])
    ctx._pending.add("a.exe")
    _run_worker(ctx, monkeypatch, _fail)

    ctx.request_signature("a.exe")
    assert not ctx._pending
    now[0] += context.SIGNATURE_RETRY + 1
    ctx.request_signature("a.exe")

    assert ctx._pending == {"a.exe"}


def test_signature_success_is_stored(ctx, monkeypatch):
    ctx._pending.add("a.exe")

    _run_worker(ctx, monkeypatch, lambda *a, **k: {"path": "a.exe", "status": "Valid", "signer": 'CN="Vendor, Inc.", O=V'})

    assert ctx.signatures == {"a.exe": {"status": "Valid", "signer": "Vendor, Inc."}}
