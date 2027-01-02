"""Offline continuity model. No device adapter, service, reset or settlement feed."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4


def _reading(value, observed, now, uncached):
    amount = Decimal(str(value))
    if (
        not amount.is_finite()
        or amount < 0
        or uncached is not True
        or not observed.tzinfo
        or not now.tzinfo
        or not timedelta(0) <= now - observed <= timedelta(seconds=30)
    ):
        raise ValueError("unverified reading")
    return amount


def preview(actor, raw, target, observed, now, *, uncached):
    """Model the signed jump separately from normal energy or manual corrections."""
    before = _reading(raw, observed, now, uncached)
    after = _reading(target, observed, now, uncached)
    if not actor or after == before:
        raise ValueError("invalid proposal")
    return dict(
        id=uuid4().hex,
        actor=actor,
        raw=str(before),
        target=str(after),
        jump=str(after - before),
        created=now.isoformat(),
    )


def confirm(journal, proposal, actor, raw, observed, now, *, admin, uncached):
    """Record intent before any hypothetical I/O. Never reissue pending intent."""
    value = _reading(raw, observed, now, uncached)
    created = datetime.fromisoformat(proposal["created"])
    if (
        admin is not True
        or actor != proposal["actor"]
        or not created < observed <= now <= created + timedelta(minutes=2)
        or value != Decimal(proposal["raw"])
        or any(t["id"] == proposal["id"] or t["phase"] != "verified" for t in journal)
    ):
        raise ValueError("invalid confirmation")
    return [
        *journal,
        dict(
            proposal,
            phase="uncertain",
            stamp=observed.isoformat(),
            month=now.strftime("%Y-%m"),
        ),
    ]


def observe(
    journal,
    operation,
    raw,
    observed,
    now,
    *,
    uncached,
    independent,
    expected_increment=None,
):
    """Require independent readback then independently metered normal pulses."""
    value = _reading(raw, observed, now, uncached)
    current = journal[-1]
    if (
        operation != current["id"]
        or independent is not True
        or observed <= datetime.fromisoformat(current["stamp"])
    ):
        raise ValueError("unverified observation")
    target = Decimal(current["target"])
    if current["phase"] == "uncertain" and value == target:
        update = dict(phase="await_increment", readback=str(value))
    elif current["phase"] == "await_increment" and expected_increment is not None:
        delta = value - target
        if delta <= 0 or delta != Decimal(str(expected_increment)):
            raise ValueError("unexpected increment")
        update = dict(phase="verified", increment=str(delta), final=str(value))
    else:
        raise ValueError("unexpected observation")
    return [*journal[:-1], dict(current, **update, stamp=observed.isoformat())]


def continuous(raw, journal):
    """Only for observations after the last operation, never retroactive."""
    if any(t["phase"] != "verified" for t in journal):
        raise ValueError("unresolved transaction")
    return Decimal(str(raw)) - sum(Decimal(t["jump"]) for t in journal)
