from functools import wraps

from flask import abort
from flask_login import current_user


def roles_required(*roles):
    """Restrict a view to logged-in users whose role is one of `roles`."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def match_access_required(view):
    """Restrict a view to admins/editors, or a referee assigned to the
    tournament named by the view's `tournament_id` URL argument.

    Unlike `roles_required`, this doesn't take a role list - it always
    checks the same three roles, since it exists specifically to guard
    the scoring routes, which all take `tournament_id`.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        from app.models import Tournament, User

        if not current_user.is_authenticated:
            abort(401)
        if current_user.role not in (User.ROLE_ADMIN, User.ROLE_EDITOR, User.ROLE_REFEREE):
            abort(403)
        tournament = Tournament.query.get_or_404(kwargs["tournament_id"])
        if not tournament.can_be_scored_by(current_user):
            abort(403)
        return view(*args, **kwargs)

    return wrapped
