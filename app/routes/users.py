from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.access_control import roles_required
from app.extensions import db
from app.models import User

users_bp = Blueprint("users", __name__, url_prefix="/users")


@users_bp.route("/")
@login_required
@roles_required(User.ROLE_ADMIN)
def list_users():
    users = User.query.order_by(User.username).all()
    return render_template("users/list.html", users=users)


@users_bp.route("/new", methods=["GET", "POST"])
@login_required
@roles_required(User.ROLE_ADMIN)
def new_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        role = request.form.get("role", "")
        password = request.form.get("password", "")
        form_data = dict(
            username=username, first_name=first_name, last_name=last_name, role=role,
            roles=User.ROLES, role_labels=User.ROLE_LABELS,
        )

        if not username or not password or role not in User.ROLES:
            flash("Vyplň přihlašovací jméno, heslo a platnou roli.", "error")
            return render_template("users/new.html", **form_data)

        if User.query.filter_by(username=username).first():
            flash("Uživatel s tímto přihlašovacím jménem už existuje.", "error")
            return render_template("users/new.html", **form_data)

        user = User(username=username, role=role, first_name=first_name, last_name=last_name)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"Účet {username} byl vytvořen.", "success")
        return redirect(url_for("users.list_users"))

    return render_template(
        "users/new.html", username="", first_name="", last_name="", role=User.ROLE_REFEREE,
        roles=User.ROLES, role_labels=User.ROLE_LABELS,
    )


@users_bp.route("/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@roles_required(User.ROLE_ADMIN)
def edit_user(user_id):
    user = User.query.get_or_404(user_id)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        role = request.form.get("role", "")
        password = request.form.get("password", "")

        if not username or role not in User.ROLES:
            flash("Vyplň přihlašovací jméno a platnou roli.", "error")
            return render_template("users/edit.html", user=user, roles=User.ROLES, role_labels=User.ROLE_LABELS)

        existing = User.query.filter_by(username=username).first()
        if existing and existing.id != user.id:
            flash("Uživatel s tímto přihlašovacím jménem už existuje.", "error")
            return render_template("users/edit.html", user=user, roles=User.ROLES, role_labels=User.ROLE_LABELS)

        if user.id == current_user.id and role != User.ROLE_ADMIN:
            flash("Nemůžeš si sám sobě odebrat administrátorskou roli.", "error")
            return render_template("users/edit.html", user=user, roles=User.ROLES, role_labels=User.ROLE_LABELS)

        user.username = username
        user.first_name = first_name
        user.last_name = last_name
        user.role = role
        if password:
            user.set_password(password)
        db.session.commit()
        flash(f"Účet {username} byl upraven.", "success")
        return redirect(url_for("users.list_users"))

    return render_template("users/edit.html", user=user, roles=User.ROLES, role_labels=User.ROLE_LABELS)


@users_bp.route("/<int:user_id>/delete", methods=["POST"])
@login_required
@roles_required(User.ROLE_ADMIN)
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("Nemůžeš smazat vlastní účet.", "error")
        return redirect(url_for("users.list_users"))
    db.session.delete(user)
    db.session.commit()
    flash(f"Účet {user.username} byl smazán.", "success")
    return redirect(url_for("users.list_users"))
