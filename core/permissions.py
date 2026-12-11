from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect
from django.utils.translation import gettext as _

from .models import can_see_costs, is_admin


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


def costs_required(view):
    """Restricts a view to people allowed to see costs and amounts."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not can_see_costs(request.user):
            messages.error(request, _("Costs and amounts are reserved for administrators."))
            return redirect("dashboard")
        return view(request, *args, **kwargs)

    return wrapper
