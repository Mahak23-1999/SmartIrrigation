"""AI farming assistant endpoint. Never fabricates answers: falls back to the Farmers' Community."""
from urllib.parse import urlencode

from flask import Blueprint, current_app, jsonify, render_template, request, url_for

import auth
from auth import login_required
from blueprints.community import clean_text, serialise_post
from db import get_db
from models import community as cm
from services import ai_assistant

bp = Blueprint("assistant", __name__)


def _provider():
    return ai_assistant.get_provider(current_app.config)


@bp.get("/assistant")
@login_required
def page():
    p = _provider()
    return render_template("assistant.html", page="assistant", ai_available=p.available(), provider=p.name)


@bp.post("/api/assistant/ask")
@login_required
def ask():
    d = request.get_json(silent=True) or {}
    q = clean_text(d.get("question"), 1000)
    if len(q) < 8 or len(q) > 1000:
        return jsonify(error="Ask your question in 8-1000 characters.", fields={"question": "Ask your question in 8-1000 characters."}), 400
    user = auth.current_user()
    ctx = f"Farmer location: {user.get('district') or ''} {user.get('state') or ''}".strip()
    result = ai_assistant.ask(_provider(), q, ctx)
    posts, _ = cm.list_posts(get_db(), {"q": q[:80], "sort": "helpful"}, 1, 4)
    result["community"] = {
        "similar_posts": [serialise_post(p) for p in posts],
        "ask_url": url_for("community.new_post") + "?" + urlencode({"title": q[:150], "body": q}),
    }
    return jsonify(result)
