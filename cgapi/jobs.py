from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from cgapi.config import AppConfig
from cgapi.providers.base import RunningProvider
from cgapi.storage import Storage

ACTIVE_JOB_STATES = {
    "scheduled",
    "starting",
    "running",
    "uploading",
    "uncertain",
    "submitted",
    "awaiting_review",
}
CANCELLABLE_STATES = {"scheduled", "starting", "running"}


class JobManager:
    """Thread-safe server-side timer and submission job state machine."""

    def __init__(self, config: AppConfig, storage: Storage, provider: RunningProvider) -> None:
        self.config = config
        self.storage = storage
        self.provider = provider
        self._lock = threading.Lock()
        self._previews: dict[str, tuple[str, dict[str, Any], float]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._shutdown_event = threading.Event()
        self._threads: dict[str, threading.Thread] = {}

    def save_preview(self, student_id: str, plan: dict[str, Any]) -> None:
        expires_at = time.time() + self.config.preview_ttl_sec
        with self._lock:
            self._prune_previews_locked()
            self._previews[plan["preview_id"]] = (student_id, dict(plan), expires_at)

    def _prune_previews_locked(self) -> None:
        now = time.time()
        expired = [pid for pid, (_, _, exp) in self._previews.items() if exp <= now]
        for pid in expired:
            self._previews.pop(pid, None)

    def get_latest_job(self, student_id: str) -> dict[str, Any] | None:
        return self.storage.get_latest_job_for_user(student_id)

    def has_active_job(self, student_id: str) -> bool:
        latest = self.storage.get_latest_job_for_user(student_id)
        return bool(latest and latest["state"] in ACTIVE_JOB_STATES)

    def start_job(self, user: dict[str, Any], preview_id: str) -> tuple[bool, dict[str, Any] | None, str | None]:
        sid = user["student_id"]
        if not preview_id:
            return False, None, "缺少方案编号，请重新查看跑步方案。"

        with self._lock:
            self._prune_previews_locked()
            latest = self.storage.get_latest_job_for_user(sid)
            if latest and latest["state"] in ACTIVE_JOB_STATES:
                return False, latest, "当前已有进行中的任务，请等待完成后再试。"

            entry = self._previews.get(preview_id)
            if entry is None or entry[0] != sid:
                return False, None, "跑步方案已失效或不存在，请重新查看方案。"

            _, plan, _ = entry
            if plan.get("blocker"):
                return False, None, str(plan["blocker"])

            # Consume preview token
            self._previews.pop(preview_id, None)

            job_id = f"job-{uuid.uuid4().hex[:12]}"
            now = time.time()
            job = self.storage.create_job(
                {
                    "id": job_id,
                    "student_id": sid,
                    "preview_id": preview_id,
                    "state": "starting",
                    "distance_km": plan["distance_km"],
                    "duration_sec": plan["duration_sec"],
                    "reference_date": plan.get("reference_date"),
                    "reference_scope": plan.get("reference_scope"),
                    "created_at": now,
                    "message": "正在准备开始计时…",
                }
            )
            cancel_ev = threading.Event()
            self._cancel_events[job_id] = cancel_ev
            worker = threading.Thread(
                target=self._run_lifecycle,
                args=(dict(user), dict(plan), job_id, cancel_ev),
                name=f"cgapi-job-{job_id}",
                daemon=True,
            )
            self._threads[job_id] = worker
            worker.start()
            return True, job, None

    def _scaled_wait(self, real_sec: float, *, min_sec: float = 0.03, max_sec: float | None = None) -> float:
        scaled = real_sec / max(self.config.time_scale, 0.01)
        if max_sec is not None:
            scaled = min(scaled, max_sec)
        return max(min_sec, scaled)

    def _run_lifecycle(
        self,
        user: dict[str, Any],
        plan: dict[str, Any],
        job_id: str,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            # 1. Starting phase
            prep_delay = self._scaled_wait(0.6, min_sec=0.02, max_sec=0.6)
            if cancel_ev.wait(timeout=prep_delay) or self._shutdown_event.is_set():
                self._mark_cancelled_if_active(job_id)
                return

            # 2. Running countdown phase
            run_wall_sec = self._scaled_wait(float(plan["duration_sec"]), min_sec=0.12)
            begin_at = time.time()
            end_at = begin_at + run_wall_sec
            self.storage.update_job(
                job_id,
                state="running",
                begin_at=begin_at,
                end_at=end_at,
                message="计时结束后自动提交。关闭页面也会继续。",
            )

            # Wait in short slices so shutdown is responsive even on long runs
            while True:
                remaining = end_at - time.time()
                if remaining <= 0:
                    break
                if cancel_ev.wait(timeout=min(remaining, 0.5)):
                    self._mark_cancelled_if_active(job_id)
                    return
                if self._shutdown_event.is_set():
                    return

            if cancel_ev.is_set():
                self._mark_cancelled_if_active(job_id)
                return

            # 3. Uploading phase (not cancellable)
            self.storage.update_job(
                job_id,
                state="uploading",
                message="计时已完成，正在向学校系统提交记录…",
            )
            upload_delay = self._scaled_wait(0.5, min_sec=0.02, max_sec=0.5)
            if self._shutdown_event.wait(timeout=upload_delay):
                return

            record = self.provider.submit_run(user, plan, begin_at, time.time(), job_id)
            now = time.time()
            self.storage.update_job(
                job_id,
                state="submitted",
                record_id=record["id"],
                checked_at=now,
                message="记录已提交，学校还没有确认是否计入次数。",
            )

            # 4. Awaiting review phase
            review_transition = self._scaled_wait(0.5, min_sec=0.02, max_sec=0.5)
            if self._shutdown_event.wait(timeout=review_transition):
                return

            self.storage.update_job(
                job_id,
                state="awaiting_review",
                checked_at=time.time(),
                message="记录已提交，等待学校审核结果。",
            )

            review_delay = self._scaled_wait(self.config.review_delay_sec, min_sec=0.08)
            if self._shutdown_event.wait(timeout=review_delay):
                return

            # 5. Review completed
            self.provider.check_review(user, record["id"], now_ts=time.time())
            self.storage.update_job(
                job_id,
                state="finished",
                checked_at=time.time(),
                message="审核结果已更新。",
            )
        except Exception as exc:  # pragma: no cover - defensive guard
            self.storage.update_job(
                job_id,
                state="failed",
                message=f"任务执行异常，已停止：{exc}",
            )
        finally:
            with self._lock:
                self._cancel_events.pop(job_id, None)
                self._threads.pop(job_id, None)

    def _mark_cancelled_if_active(self, job_id: str) -> None:
        current = self.storage.get_job(job_id)
        if current and current["state"] in CANCELLABLE_STATES:
            self.storage.update_job(job_id, state="cancelled", message="任务已取消。")

    def cancel_job(self, student_id: str, *, reason: str = "任务已取消。") -> tuple[bool, dict[str, Any] | None, str | None]:
        with self._lock:
            latest = self.storage.get_latest_job_for_user(student_id)
            if not latest:
                return False, None, "当前没有进行中的任务。"
            if latest["state"] == "uploading":
                return False, latest, "正在提交记录，当前无法取消。"
            if latest["state"] not in CANCELLABLE_STATES:
                return False, latest, "当前任务状态不支持取消。"

            ev = self._cancel_events.get(latest["id"])
            if ev is not None:
                ev.set()
            updated = self.storage.update_job(latest["id"], state="cancelled", message=reason)
            return True, updated, None

    def cancel_unsubmitted_on_logout(self, student_id: str) -> None:
        latest = self.storage.get_latest_job_for_user(student_id)
        if latest and latest["state"] in CANCELLABLE_STATES:
            self.cancel_job(student_id, reason="因退出登录，未提交的任务已取消。")

    def shutdown(self) -> None:
        self._shutdown_event.set()
        with self._lock:
            threads = list(self._threads.values())
        for t in threads:
            t.join(timeout=1.5)
