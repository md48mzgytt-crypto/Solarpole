"""Login lock: after MAX_FAILURES wrong passwords within WINDOW, the username is refused for LOCK_TIME.

Counted per username (lower-cased, like the login box), in the database, so it works on every server
and survives a restart. Unknown usernames are counted too, so the answer never tells whether a name exists.
"""
from datetime import timedelta
import math

from django.utils import timezone

MAX_FAILURES = 5
WINDOW = timedelta(minutes=15)
LOCK_TIME = timedelta(minutes=15)


def normalise(username):
    return (username or "").strip().lower()[:150]


def client_ip(request):
    if request is None:
        return ""
    # Render puts the visitor's address last in X-Forwarded-For; only used for information.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = forwarded.split(",")[-1].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    return ip[:64]


def minutes_left(username):
    """Minutes before this username may try again (0 = not locked)."""
    from .models import LoginLock
    name = normalise(username)
    if not name:
        return 0
    lock = LoginLock.objects.filter(username=name).first()
    if not lock or not lock.is_locked:
        return 0
    return max(1, math.ceil((lock.locked_until - timezone.now()).total_seconds() / 60))


def record_failure(username, request=None):
    from .audit import log_event
    from .models import AuditEntry, LoginLock
    name = normalise(username)
    if not name:
        return
    now = timezone.now()
    lock, _created = LoginLock.objects.get_or_create(username=name)
    if not lock.first_failure or now - lock.first_failure > WINDOW or (lock.locked_until and lock.locked_until <= now):
        lock.failures, lock.first_failure, lock.locked_until = 0, now, None
    lock.failures += 1
    lock.last_failure = now
    lock.last_ip = client_ip(request)
    just_locked = lock.failures >= MAX_FAILURES and not lock.is_locked
    if just_locked:
        lock.locked_until = now + LOCK_TIME
    lock.save()
    if just_locked:
        log_event(AuditEntry.LOCKED, object_type="core.loginlock", object_id=lock.pk, object_repr=name,
                  changes={"failures": lock.failures, "last_ip": lock.last_ip}, username=name)


def record_success(username):
    from .models import LoginLock
    LoginLock.objects.filter(username=normalise(username)).exclude(failures=0, locked_until=None).update(
        failures=0, first_failure=None, locked_until=None)


def unlock(lock, by_user):
    from .audit import log_event
    from .models import AuditEntry
    lock.failures, lock.first_failure, lock.locked_until = 0, None, None
    lock.save()
    log_event(AuditEntry.UNLOCKED, object_type="core.loginlock", object_id=lock.pk, object_repr=lock.username,
              user=by_user)
