from __future__ import annotations

import math
import time
from typing import Any

from flask import Blueprint, current_app, jsonify, render_template, request, session

bp = Blueprint("cgapi", __name__)


def _login_required_response():
    return (
        jsonify(
            {
                "ok": False,
                "code": "login_required",
                "error": "请先使用学号和密码登录。",
            }
        ),
        401,
    )


def _current_user() -> dict[str, Any] | None:
    user = session.get("user")
    if isinstance(user, dict) and user.get("student_id"):
        return user
    return None


def _parse_optional_positive_float(raw: Any, label: str) -> tuple[float | None, str | None]:
    if raw is None or raw == "":
        return None, None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None, f"{label}应为大于 0 的数字。"
    if not math.isfinite(value) or value <= 0:
        return None, f"{label}应为大于 0 的数字。"
    return value, None


@bp.after_app_request
def _apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/", methods=["GET"])
def index():
    cfg = current_app.extensions["cgapi_config"]
    return render_template(
        "index.html",
        activity_end=cfg.activity_end,
        school_rules_url=cfg.school_rules_url,
    )


@bp.route("/api/stats", methods=["GET"])
def api_stats():
    storage = current_app.extensions["cgapi_storage"]
    return jsonify({"ok": True, "stats": storage.get_site_stats()})


@bp.route("/api/session", methods=["GET"])
def api_session():
    user = _current_user()
    return jsonify({"ok": True, "authenticated": bool(user), "user": user})


@bp.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form.to_dict() if request.form else {}

    student_id = str(data.get("student_id") or data.get("username") or "").strip()
    password = str(data.get("password") or "")
    captcha_code = str(data.get("captcha_code") or "").strip()

    provider = current_app.extensions["cgapi_provider"]
    auth_state = session.get("auth_state")
    if not isinstance(auth_state, dict):
        auth_state = {}

    result = provider.authenticate(student_id, password, captcha_code, auth_state)
    session["auth_state"] = result.auth_state

    if result.ok and result.user:
        session["user"] = result.user
        session.pop("auth_state", None)
        return jsonify({"ok": True, "user": result.user})

    payload: dict[str, Any] = {
        "ok": False,
        "error": result.error or "登录失败，请稍后重试。",
    }
    if result.code:
        payload["code"] = result.code
    if result.captcha_image:
        payload["captcha_image"] = result.captcha_image
    status = 200 if result.code == "captcha_required" else 400
    return jsonify(payload), status


@bp.route("/api/captcha", methods=["POST"])
def api_captcha():
    provider = current_app.extensions["cgapi_provider"]
    auth_state = session.get("auth_state")
    if not isinstance(auth_state, dict):
        auth_state = {}
    image, next_state = provider.refresh_captcha(auth_state)
    session["auth_state"] = next_state
    return jsonify({"ok": True, "captcha_image": image})


@bp.route("/api/logout", methods=["POST"])
def api_logout():
    user = _current_user()
    if user:
        job_manager = current_app.extensions["cgapi_jobs"]
        job_manager.cancel_unsubmitted_on_logout(user["student_id"])
    session.clear()
    return jsonify({"ok": True})


@bp.route("/api/terms", methods=["GET"])
def api_terms():
    user = _current_user()
    if not user:
        return _login_required_response()
    provider = current_app.extensions["cgapi_provider"]
    terms = provider.list_terms(user)
    return jsonify({"ok": True, "terms": terms})


@bp.route("/api/records", methods=["POST"])
def api_records():
    user = _current_user()
    if not user:
        return _login_required_response()
    data = request.get_json(silent=True) or {}
    term_id = str(data.get("term_id") or "").strip() or None
    provider = current_app.extensions["cgapi_provider"]
    result = provider.fetch_records(user, term_id)
    return jsonify({"ok": True, **result})


@bp.route("/api/preview", methods=["POST"])
def api_preview():
    user = _current_user()
    if not user:
        return _login_required_response()

    job_manager = current_app.extensions["cgapi_jobs"]
    if job_manager.has_active_job(user["student_id"]):
        return jsonify({"ok": False, "error": "当前已有进行中的任务，请等待完成后再查看方案。"}), 409

    data = request.get_json(silent=True) or {}
    target_km, err = _parse_optional_positive_float(data.get("target_km"), "距离")
    if err:
        return jsonify({"ok": False, "error": err}), 400
    duration_min, err = _parse_optional_positive_float(data.get("duration_min"), "时长")
    if err:
        return jsonify({"ok": False, "error": err}), 400

    provider = current_app.extensions["cgapi_provider"]
    result = provider.preview_run(user, target_km, duration_min, now_ts=time.time())
    if result.ok and result.plan:
        job_manager.save_preview(user["student_id"], result.plan)
        public_plan = {
            "preview_id": result.plan["preview_id"],
            "distance_km": result.plan["distance_km"],
            "duration_sec": result.plan["duration_sec"],
            "reference_date": result.plan["reference_date"],
            "reference_scope": result.plan["reference_scope"],
            "distance_note": result.plan.get("distance_note") or "",
            "skipped_count": int(result.plan.get("skipped_count") or 0),
            "blocker": result.plan.get("blocker"),
        }
        return jsonify({"ok": True, "plan": public_plan})

    return (
        jsonify(
            {
                "ok": False,
                "error": result.error or "暂时没有找到合适的路线，请稍后再试。",
                "reference_checks": result.reference_checks,
                "checked_count": result.checked_count,
            }
        ),
        400,
    )


@bp.route("/api/submit", methods=["POST"])
def api_submit():
    user = _current_user()
    if not user:
        return _login_required_response()
    data = request.get_json(silent=True) or {}
    preview_id = str(data.get("preview_id") or "").strip()

    job_manager = current_app.extensions["cgapi_jobs"]
    ok, job, error = job_manager.start_job(user, preview_id)
    if ok and job:
        return jsonify({"ok": True, "job": job})
    return jsonify({"ok": False, "error": error or "没能开始计时，请重新选择方案。", "job": job}), 400


@bp.route("/api/job", methods=["GET"])
def api_job():
    user = _current_user()
    if not user:
        return _login_required_response()
    job_manager = current_app.extensions["cgapi_jobs"]
    job = job_manager.get_latest_job(user["student_id"])
    return jsonify({"ok": True, "job": job, "server_time": time.time()})


@bp.route("/api/job/cancel", methods=["POST"])
def api_job_cancel():
    user = _current_user()
    if not user:
        return _login_required_response()
    job_manager = current_app.extensions["cgapi_jobs"]
    ok, job, error = job_manager.cancel_job(user["student_id"])
    if ok:
        return jsonify({"ok": True, "job": job})
    return jsonify({"ok": False, "error": error or "取消失败，请刷新任务状态。", "job": job}), 400
