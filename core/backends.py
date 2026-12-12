from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from . import lockout


class LockoutModelBackend(ModelBackend):
    """Normal username/password check, refused while the username is locked after too many wrong passwords.

    Used by every login page (the SolarPole login and the /admin/ login).
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(self.UserModel.USERNAME_FIELD)
        if username is None or password is None:
            return None
        if lockout.minutes_left(username):
            raise PermissionDenied  # stops here: the password is not even checked
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            lockout.record_failure(username, request)
        else:
            lockout.record_success(username)
        return user
