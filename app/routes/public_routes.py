"""
SupportDeskAI - Public Website Routes
-------------------------------------
Serves public informational pages (Home, About, Help Center, Contact).
"""

from flask import Blueprint, flash, redirect, render_template, request, url_for

public_bp = Blueprint("public", __name__)


@public_bp.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        flash("Thank you for reaching out! Our team will get back to you shortly.", "success")
        return redirect(url_for("index") + "#contact")
    return render_template("index.html")


@public_bp.route("/about")
def about():
    return render_template("about.html")


@public_bp.route("/help")
def help():
    return render_template("help.html")
