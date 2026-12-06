from __future__ import annotations

import math
import random
import statistics
import time
import uuid
from collections import Counter
from datetime import datetime
from typing import Any

from cgapi.captcha import generate_captcha
from cgapi.config import AppConfig, beijing_now
from cgapi.providers.base import AuthResult, PreviewResult, RunningProvider
from cgapi.storage import Storage, hash_password, resolve_status_kind

DEFAULT_TERMS = [
    {"id": "2026-fall", "name": "2026-2027学年第一学期", "current": True},
    {"id": "2026-spring", "name": "2025-2026学年第二学期", "current": False},
    {"id": "2025-fall", "name": "2025-2026学年第一学期", "current": False},
]

DEMO_ACCOUNTS = [
    ("2023210001", "林知行", "123456"),
    ("2023210002", "苏清禾", "123456"),
    ("2023210003", "陈默", "123456"),
]


def _format_hms(total_sec: int) -> str:
    sec = max(0, int(round(total_sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _format_pace(distance_km: float, duration_sec: int) -> str:
    if distance_km <= 0:
        return "--"
    pace_sec = int(round(duration_sec / distance_km))
    m, s = divmod(pace_sec, 60)
    return f"{m:02d}'{s:02d}\""


def _compute_metrics(distance_km: float, duration_sec: int, *, step_minute: int | None = None) -> dict[str, Any]:
    hours = max(duration_sec / 3600.0, 1e-6)
    avg_speed = round(distance_km / hours, 2)
    cadence = step_minute if step_minute is not None else int(round(min(182, max(152, 148 + avg_speed * 1.9))))
    step_count = int(round(cadence * (duration_sec / 60.0)))
    calorie = int(round(distance_km * 68.5))
    return {
        "active_time": _format_hms(duration_sec),
        "avg_pace": _format_pace(distance_km, duration_sec),
        "avg_speed": avg_speed,
        "step_count": step_count,
        "step_minute": cadence,
        "calorie": calorie,
    }


def _parse_beijing_dt(raw: str) -> datetime | None:
    try:
        return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


class LocalProvider(RunningProvider):
    """Self-contained local SQLite provider implementing full NJTECH running station semantics."""

    def __init__(self, config: AppConfig, storage: Storage) -> None:
        self.config = config
        self.storage = storage
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        self.storage.ensure_terms(DEFAULT_TERMS)
        for student_id, name, password in DEMO_ACCOUNTS:
            pw_hash = hash_password(password, student_id)
            self.storage.upsert_user(student_id, name, password_hash=pw_hash, is_demo=True)
            if self.storage.count_user_records(student_id) == 0:
                self._seed_demo_records(student_id)

    def _seed_demo_records(self, student_id: str) -> None:
        now = time.time()

        def make_rec(
            rec_id: str,
            term_id: str,
            begin_str: str,
            distance_km: float,
            duration_sec: int,
            *,
            geometry_km: float | None = None,
            is_valid: str = "1",
            check_status: str = "1",
            valid_count: int | None = 1,
            tip: str = "运动有效",
            route_issue: str | None = None,
            step_minute: int | None = None,
            events: list[dict[str, Any]] | None = None,
        ) -> None:
            dt = _parse_beijing_dt(begin_str)
            end_str = (
                datetime.fromtimestamp(dt.timestamp() + duration_sec).strftime("%Y-%m-%d %H:%M:%S")
                if dt
                else begin_str
            )
            metrics = _compute_metrics(distance_km, duration_sec, step_minute=step_minute)
            self.storage.insert_record(
                {
                    "id": rec_id,
                    "student_id": student_id,
                    "term_id": term_id,
                    "begin_time": begin_str,
                    "end_time": end_str,
                    "odometer": round(distance_km, 2),
                    "geometry_km": round(geometry_km if geometry_km is not None else distance_km * 0.99, 2),
                    "duration_sec": duration_sec,
                    "is_valid": is_valid,
                    "check_status": check_status,
                    "valid_count": valid_count,
                    "tip": tip,
                    "route_issue": route_issue,
                    "created_at": now - 86400,
                    **metrics,
                },
                initial_events=events,
            )

        if student_id == "2023210001":
            # Latest run has GPS drift > 12% so preview skips it and uses the previous clean route
            make_rec(
                "rec-001-drift",
                "2026-fall",
                "2026-12-04 17:42:10",
                2.52,
                885,
                geometry_km=2.09,
                tip="运动有效",
                route_issue="轨迹几何里程与记录里程偏差偏大（17.1%），已自动跳过",
            )
            make_rec("rec-001-v1", "2026-fall", "2026-12-02 18:15:00", 2.46, 868, geometry_km=2.44)
            make_rec("rec-001-v2", "2026-fall", "2026-11-30 16:50:12", 2.28, 812, geometry_km=2.26)
            make_rec(
                "rec-001-excl",
                "2026-fall",
                "2026-11-30 20:10:05",
                2.15,
                780,
                geometry_km=2.14,
                is_valid="1",
                check_status="1",
                valid_count=0,
                tip="当日只计一次有效运动",
            )
            make_rec(
                "rec-001-pending",
                "2026-fall",
                "2026-11-28 19:05:22",
                2.64,
                942,
                geometry_km=2.62,
                is_valid="0",
                check_status="0",
                valid_count=None,
                tip="待审核，请次日再次查询",
            )
            make_rec(
                "rec-001-revoked",
                "2026-fall",
                "2026-11-25 18:22:18",
                2.31,
                530,
                geometry_km=2.29,
                is_valid="-1",
                check_status="-1",
                valid_count=0,
                tip="配速异常，未通过审核",
                events=[
                    {"observed_at": now - 86400 * 11, "status": "valid", "tip": "运动有效"},
                    {"observed_at": now - 86400 * 10, "status": "invalid", "tip": "配速异常，未通过审核"},
                ],
            )
            make_rec(
                "rec-001-late",
                "2026-fall",
                "2026-11-20 22:48:00",
                2.20,
                795,
                geometry_km=2.18,
                is_valid="-1",
                check_status="-1",
                valid_count=0,
                tip="不在规定跑步时段内（06:00-22:30）",
            )
            make_rec("rec-001-v3", "2026-fall", "2026-11-16 07:20:30", 3.05, 1110, geometry_km=3.02)
            # Past terms
            make_rec("rec-001-s1", "2026-spring", "2026-05-18 17:30:00", 2.40, 860, geometry_km=2.39)
            make_rec("rec-001-s2", "2026-spring", "2026-05-11 18:05:00", 2.55, 920, geometry_km=2.52)
            make_rec("rec-001-f1", "2025-fall", "2025-11-08 16:40:00", 2.22, 815, geometry_km=2.20)
        elif student_id == "2023210002":
            # Current term has only an unsuitable route -> preview falls back to history term
            make_rec(
                "rec-002-bad",
                "2026-fall",
                "2026-12-01 17:00:00",
                2.10,
                760,
                geometry_km=1.62,
                tip="运动有效",
                route_issue="轨迹计算里程偏差超过 12%，不适合作为参考路线",
            )
            make_rec("rec-002-hist", "2026-spring", "2026-05-20 18:10:00", 2.38, 855, geometry_km=2.36)
        elif student_id == "2023210003":
            # Only unsuitable routes -> triggers reference_checks error panel on preview
            make_rec(
                "rec-003-bad1",
                "2026-fall",
                "2026-12-03 18:10:00",
                2.40,
                840,
                geometry_km=1.78,
                tip="运动有效",
                route_issue="轨迹采样点缺失导致几何里程偏差过大（25.8%）",
            )
            make_rec(
                "rec-003-bad2",
                "2026-spring",
                "2026-04-15 17:30:00",
                1.18,
                430,
                geometry_km=1.16,
                is_valid="-1",
                check_status="-1",
                valid_count=0,
                tip="里程未达最低要求",
                route_issue="历史记录里程低于 1.50 km，无法作为有效路线参考",
            )
        else:
            # Dynamically provisioned local user gets 2 clean starter runs
            make_rec(f"rec-{student_id}-1", "2026-fall", "2026-12-01 17:35:00", 2.35, 845, geometry_km=2.33)
            make_rec(f"rec-{student_id}-2", "2026-spring", "2026-05-12 18:05:00", 2.50, 900, geometry_km=2.48)

    # --- Auth ---
    def _need_captcha(self, auth_state: dict[str, Any]) -> bool:
        if self.config.captcha_mode == "always":
            return True
        if self.config.captcha_mode == "off":
            return False
        # "auto": require captcha after 1 failed attempt or if a captcha challenge is active
        return bool(auth_state.get("captcha_required")) or int(auth_state.get("fail_count") or 0) >= 1

    def refresh_captcha(self, auth_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        code, image = generate_captcha()
        next_state = dict(auth_state)
        next_state["captcha_code"] = code
        next_state["captcha_required"] = True
        return image, next_state

    def authenticate(
        self,
        student_id: str,
        password: str,
        captcha_code: str,
        auth_state: dict[str, Any],
    ) -> AuthResult:
        sid = student_id.strip()
        next_state = dict(auth_state)

        if not sid or not password:
            return AuthResult(ok=False, error="请输入学号和学校登录密码。", auth_state=next_state)
        if not sid.isdigit() or len(sid) < 6:
            return AuthResult(ok=False, error="学号格式不正确，请输入 6 位以上数字学号。", auth_state=next_state)

        # Check captcha requirement first
        if self._need_captcha(next_state):
            expected = str(next_state.get("captcha_code") or "").strip().upper()
            provided = captcha_code.strip().upper()
            if not expected or not provided:
                img, next_state = self.refresh_captcha(next_state)
                return AuthResult(
                    ok=False,
                    code="captcha_required",
                    error="需要验证图片验证码后继续登录。",
                    captcha_image=img,
                    auth_state=next_state,
                )
            if provided != expected:
                img, next_state = self.refresh_captcha(next_state)
                return AuthResult(
                    ok=False,
                    code="captcha_required",
                    error="验证码不正确，请重新输入。",
                    captcha_image=img,
                    auth_state=next_state,
                )

        existing = self.storage.get_user(sid)
        if existing and existing["is_demo"]:
            if hash_password(password, sid) != existing["password_hash"]:
                next_state["fail_count"] = int(next_state.get("fail_count") or 0) + 1
                next_state.pop("captcha_code", None)
                if self.config.captcha_mode in {"auto", "always"}:
                    next_state["captcha_required"] = True
                return AuthResult(
                    ok=False,
                    error="学号或密码错误，请检查后重试。（演示账号密码为 123456）",
                    auth_state=next_state,
                )
            user = {"student_id": existing["student_id"], "student_name": existing["student_name"]}
        elif existing:
            # Non-demo user (password was never stored)
            if len(password) < 4:
                next_state["fail_count"] = int(next_state.get("fail_count") or 0) + 1
                return AuthResult(ok=False, error="密码长度过短，请重新输入。", auth_state=next_state)
            user = {"student_id": existing["student_id"], "student_name": existing["student_name"]}
        else:
            if self.config.strict_demo_users:
                next_state["fail_count"] = int(next_state.get("fail_count") or 0) + 1
                if self.config.captcha_mode in {"auto", "always"}:
                    next_state["captcha_required"] = True
                return AuthResult(
                    ok=False,
                    error="未找到该测试账号。请使用预置演示学号（如 2023210001 / 123456）。",
                    auth_state=next_state,
                )
            if len(password) < 4:
                next_state["fail_count"] = int(next_state.get("fail_count") or 0) + 1
                return AuthResult(ok=False, error="密码长度过短，请重新输入。", auth_state=next_state)
            # Never store user password for dynamic accounts
            user = self.storage.upsert_user(sid, f"南工大同学({sid[-4:]})", password_hash=None, is_demo=False)
            self._seed_demo_records(sid)

        # Clear auth challenge state on success
        return AuthResult(ok=True, user=user, auth_state={})

    # --- Terms & Records ---
    def list_terms(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        return self.storage.list_terms()

    def _build_analysis(self, records: list[dict[str, Any]], term: dict[str, Any]) -> dict[str, Any]:
        reasons_counter: Counter[str] = Counter()
        outside_dates = 0
        outside_hours = 0
        valid_odos: list[float] = []
        valid_speeds: list[float] = []
        valid_steps: list[int] = []

        act_start = self.config.activity_start
        act_end = self.config.activity_end

        for r in records:
            kind = resolve_status_kind(r)
            if kind == "valid":
                valid_odos.append(float(r["odometerValue"]))
                valid_speeds.append(float(r["avgSpeedValue"]))
                valid_steps.append(int(r["stepMinute"]))
            elif kind == "invalid":
                reason = str(r.get("tip") or "学校未返回具体原因").strip()
                reasons_counter[reason] += 1
                dt = _parse_beijing_dt(str(r.get("beginTime") or ""))
                if dt:
                    d_str = dt.strftime("%Y-%m-%d")
                    if term.get("current") and (d_str < act_start or d_str > act_end):
                        outside_dates += 1
                    t = dt.time()
                    if t < self.config.daily_start or t > self.config.daily_end:
                        outside_hours += 1

        def summarize(vals: list[float] | list[int], digits: int = 2) -> dict[str, Any] | None:
            if not vals:
                return None
            return {
                "min": round(min(vals), digits) if digits else int(min(vals)),
                "max": round(max(vals), digits) if digits else int(max(vals)),
                "median": round(statistics.median(vals), digits) if digits else int(round(statistics.median(vals))),
            }

        valid_ranges: dict[str, Any] = {}
        if valid_odos:
            valid_ranges["odometer"] = summarize(valid_odos, 2)
        if valid_speeds:
            valid_ranges["avgSpeed"] = summarize(valid_speeds, 2)
        if valid_steps:
            valid_ranges["stepMinute"] = summarize(valid_steps, 0)

        return {
            "reasons": [{"reason": k, "count": v} for k, v in reasons_counter.most_common()],
            "timing": {
                "outside_activity_dates": outside_dates,
                "outside_daily_hours": outside_hours,
            },
            "valid_ranges": valid_ranges,
            "rules": {
                "activity_start": act_start,
                "activity_end": act_end,
                "source": self.config.school_rules_url,
            },
            "note": "统计仅基于已读取的学期记录，不代表学校最终审核标准。",
        }

    def fetch_records(self, user: dict[str, Any], term_id: str | None) -> dict[str, Any]:
        term = self.storage.get_term(term_id)
        if not term:
            term = self.storage.get_term(None) or DEFAULT_TERMS[0]
        rows = self.storage.list_records(user["student_id"], term["id"], record_audit=True)
        analysis = self._build_analysis(rows, term)
        return {
            "term": term,
            "records": {"data": rows},
            "analysis": analysis,
        }

    # --- Preview & Route Sampling ---
    def _evaluate_schedule_blocker(self, student_id: str, now_ts: float) -> str | None:
        dt = beijing_now(now_ts)
        today_str = dt.strftime("%Y-%m-%d")

        if self.config.enforce_schedule:
            if today_str > self.config.activity_end:
                return f"本学期活动已于 {self.config.activity_end} 截止，当前无法开始计时。"
            if today_str < self.config.activity_start:
                return f"本学期活动尚未开始（开始日期 {self.config.activity_start}）。"
            current_t = dt.time()
            if current_t < self.config.daily_start or current_t > self.config.daily_end:
                return "当前不在 06:00–22:30 有效跑步时段内，请在有效时段再开始计时。"

        today_count = self.storage.count_valid_runs_on_date(student_id, today_str)
        if today_count >= self.config.max_daily_valid:
            return f"今天已有 {today_count} 次有效或待审核记录，每天最多计入 {self.config.max_daily_valid} 次。"
        return None

    def preview_run(
        self,
        user: dict[str, Any],
        target_km: float | None,
        duration_min: float | None,
        now_ts: float | None = None,
    ) -> PreviewResult:
        now = float(now_ts if now_ts is not None else time.time())
        sid = user["student_id"]

        if target_km is not None and (target_km < 1.0 or target_km > 15.0):
            return PreviewResult(ok=False, error="自定义距离请在 1.0 至 15.0 公里之间。")
        if duration_min is not None and (duration_min < 5.0 or duration_min > 120.0):
            return PreviewResult(ok=False, error="自定义时长请在 5 至 120 分钟之间。")

        terms = self.storage.list_terms()
        current_term = next((t for t in terms if t["current"]), None)
        current_term_id = current_term["id"] if current_term else "2026-fall"

        all_records = self.storage.list_records(sid, None, record_audit=False)
        # Prioritize current term first (newest first), then past terms (newest first)
        ordered = [r for r in all_records if r["termId"] == current_term_id] + [
            r for r in all_records if r["termId"] != current_term_id
        ]

        chosen: dict[str, Any] | None = None
        chosen_scope = "current"
        checks: list[dict[str, Any]] = []
        skipped_count = 0

        for rec in ordered:
            scope = "current" if rec["termId"] == current_term_id else "history"
            recorded_km = float(rec["odometerValue"])
            geometry_km = float(rec["geometryKm"])
            deviation_pct = round(abs(recorded_km - geometry_km) / max(recorded_km, 0.01) * 100.0, 1)
            date_label = str(rec["beginTime"])[:10]

            reason = rec.get("routeIssue")
            if not reason:
                if recorded_km < 1.5:
                    reason = "历史记录里程过短（低于 1.50 km），不适合作为路线模板。"
                elif deviation_pct > 10.0:
                    reason = f"轨迹计算里程与记录里程相差 {deviation_pct}%（超过 10% 阈值），已跳过。"
                elif resolve_status_kind(rec) == "invalid":
                    reason = f"原记录未通过学校审核（{rec['tip']}），不作为参考路线。"

            if reason:
                skipped_count += 1
                checks.append(
                    {
                        "date": date_label,
                        "scope": scope,
                        "recorded_km": round(recorded_km, 2),
                        "geometry_km": round(geometry_km, 2),
                        "deviation_percent": deviation_pct,
                        "reason": reason,
                    }
                )
                continue

            chosen = rec
            chosen_scope = scope
            break

        if chosen is None:
            return PreviewResult(
                ok=False,
                error="未找到适合采样的历史路线，请查看下方路线检查结果。",
                checked_count=len(checks),
                reference_checks=checks[:6],
            )

        base_km = float(chosen["odometerValue"])
        base_sec = int(chosen["durationSec"])
        rng = random.SystemRandom()

        distance_note = ""
        if target_km is not None:
            distance_km = round(target_km, 2)
            distance_note = f"已按你指定的 {distance_km} 公里生成方案。"
        else:
            # Slight natural jitter around reference route (+/- 4%)
            distance_km = round(max(2.02, base_km * rng.uniform(0.97, 1.04)), 2)

        if duration_min is not None:
            duration_sec = int(round(duration_min * 60))
        else:
            ref_pace_sec = base_sec / max(base_km, 0.1)
            pace_sec = min(max(ref_pace_sec * rng.uniform(0.97, 1.04), 270.0), 480.0)
            duration_sec = int(round(distance_km * pace_sec))

        # Sanity-check resulting average speed (km/h)
        speed_kmh = distance_km / max(duration_sec / 3600.0, 1e-6)
        if speed_kmh > 15.5:
            return PreviewResult(
                ok=False,
                error=f"当前距离与时长对应均速过高（{speed_kmh:.1f} km/h），容易审核不通过，请适当增加时长或减小距离。",
            )
        if speed_kmh < 4.5:
            return PreviewResult(
                ok=False,
                error=f"当前距离与时长对应均速过慢（{speed_kmh:.1f} km/h），请适当减少时长或增加距离。",
            )

        blocker = self._evaluate_schedule_blocker(sid, now)
        plan = {
            "preview_id": uuid.uuid4().hex,
            "distance_km": distance_km,
            "duration_sec": duration_sec,
            "reference_date": str(chosen["beginTime"])[:10],
            "reference_scope": chosen_scope,
            "distance_note": distance_note,
            "skipped_count": skipped_count,
            "blocker": blocker,
            "reference_record_id": chosen["id"],
            "created_at": now,
        }
        return PreviewResult(
            ok=True,
            plan=plan,
            reference_checks=checks[:6],
            checked_count=len(checks),
        )

    # --- Submission & Review ---
    def submit_run(
        self,
        user: dict[str, Any],
        plan: dict[str, Any],
        begin_at: float,
        end_at: float,
        job_id: str,
    ) -> dict[str, Any]:
        sid = user["student_id"]
        current_term = self.storage.get_term(None) or DEFAULT_TERMS[0]
        distance_km = float(plan["distance_km"])
        duration_sec = int(plan["duration_sec"])

        begin_dt = beijing_now(begin_at)
        end_dt = beijing_now(begin_at + duration_sec)
        metrics = _compute_metrics(distance_km, duration_sec)
        geom_km = round(distance_km * random.SystemRandom().uniform(0.985, 1.008), 2)
        deviation_pct = round(abs(distance_km - geom_km) / max(distance_km, 0.01) * 100.0, 2)

        rec_id = f"rec-{uuid.uuid4().hex[:12]}"
        now = time.time()
        record_payload = {
            "id": rec_id,
            "student_id": sid,
            "term_id": current_term["id"],
            "begin_time": begin_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "end_time": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "odometer": distance_km,
            "geometry_km": geom_km,
            "duration_sec": duration_sec,
            "is_valid": "0",
            "check_status": "0",
            "valid_count": None,
            "tip": "待审核",
            "route_issue": None,
            "source_job_id": job_id,
            "created_at": now,
            **metrics,
        }
        self.storage.insert_record(
            record_payload,
            initial_events=[{"observed_at": now, "status": "pending", "tip": "待审核"}],
        )
        self.storage.record_diagnostic(
            student_id=sid,
            job_id=job_id,
            record_id=rec_id,
            distance_km=distance_km,
            duration_sec=duration_sec,
            step_minute=int(metrics["step_minute"]),
            geometry_deviation_pct=deviation_pct,
            initial_status="pending",
        )
        return self.storage.get_record(rec_id, include_audit=True)  # type: ignore[return-value]

    def check_review(
        self,
        user: dict[str, Any],
        record_id: str,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        now = float(now_ts if now_ts is not None else time.time())
        rec = self.storage.get_record(record_id, include_audit=False)
        if not rec:
            return None

        # Count other valid runs on the same day
        day_prefix = str(rec["beginTime"])[:10]
        same_day = [
            r
            for r in self.storage.list_records(user["student_id"], None, record_audit=False)
            if r["id"] != record_id
            and str(r["beginTime"]).startswith(day_prefix)
            and resolve_status_kind(r) == "valid"
        ]

        speed = float(rec["avgSpeedValue"])
        dist = float(rec["odometerValue"])
        dt = _parse_beijing_dt(str(rec["beginTime"]))
        out_of_hours = bool(
            self.config.enforce_schedule
            and dt
            and (dt.time() < self.config.daily_start or dt.time() > self.config.daily_end)
        )

        if out_of_hours:
            return self.storage.update_record_review(
                record_id,
                is_valid="-1",
                check_status="-1",
                valid_count=0,
                tip="不在规定跑步时段内（06:00-22:30）",
                observed_at=now,
            )
        if dist < 2.0 or speed > 15.0 or speed < 5.0:
            return self.storage.update_record_review(
                record_id,
                is_valid="-1",
                check_status="-1",
                valid_count=0,
                tip="里程或配速不符合学校要求",
                observed_at=now,
            )
        if len(same_day) >= self.config.max_daily_valid:
            return self.storage.update_record_review(
                record_id,
                is_valid="1",
                check_status="1",
                valid_count=0,
                tip="当日只计一次有效运动",
                observed_at=now,
            )
        return self.storage.update_record_review(
            record_id,
            is_valid="1",
            check_status="1",
            valid_count=1,
            tip="运动有效",
            observed_at=now,
        )
