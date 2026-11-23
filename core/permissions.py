from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect
from django.utils.translation import gettext as _

from .models import is_admin


def admin_required(view):
    """Restricts a view to Administrators (owner / manager)."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not is_admin(request.user):
            messages.error(request, _("This action is reserved for administrators."))
            return redirect("dashboard")
        return view(request, *args, **kwargs)

    return wrapper


class AdminRequiredMixin:
    def dispatch(self, request, *args, **kwargs):
        if not is_admin(request.user):
            messages.error(request, _("This action is reserved for administrators."))
            return redirect("dashboard")
        return super().dispatch(request, *args, **kwargs)
