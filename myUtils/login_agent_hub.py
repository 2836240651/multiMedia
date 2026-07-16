"""本机登录助手（双手）与服务器（大脑）之间的任务调度。"""
from __future__ import annotations

import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from queue import Empty, Queue
from typing import Any

AGENT_TTL_SECONDS = 45
JOB_TIMEOUT_SECONDS = 8 * 60
PAIR_CODE_TTL_SECONDS = 10 * 60


@dataclass
class AgentJob:
    job_id: str
    kind: str  # login | publish
    platform: str
    account_name: str
    owner_id: int
    account_db_id: str | None
    profile_dir: str
    status_queue: Queue
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    done: bool = False


# Backward-compatible alias
LoginJob = AgentJob


@dataclass
class AgentSession:
    owner_id: int
    username: str
    hostname: str
    platform_name: str
    last_seen: float = field(default_factory=time.time)
    job_queue: Queue = field(default_factory=Queue)
    capabilities: list[str] | None = None  # None=未知（尝试派发）；显式列表则严格判断


_lock = threading.Lock()
_agents: dict[int, AgentSession] = {}
_jobs: dict[str, AgentJob] = {}
_pair_codes: dict[str, dict] = {}
# (owner_id, kind, account_name) -> monotonic 截止时间；防 SSE 断线重连秒级连环 /login
_dispatch_cooldown_until: dict[tuple, float] = {}
_DISPATCH_COOLDOWN_SECONDS = 12.0


def create_pair_code(owner_id: int, username: str) -> str:
    """生成 6 位连接码，供本机助手一次性配对。"""
    with _lock:
        for _ in range(20):
            code = f"{random.randint(100000, 999999)}"
            if code not in _pair_codes:
                _pair_codes[code] = {
                    "owner_id": owner_id,
                    "username": username,
                    "created_at": _now(),
                }
                return code
    raise RuntimeError("无法生成连接码，请稍后重试")


def consume_pair_code(code: str) -> tuple[int, str] | None:
    code = (code or "").strip()
    if not code:
        return None
    with _lock:
        entry = _pair_codes.pop(code, None)
    if not entry:
        return None
    if _now() - float(entry.get("created_at", 0)) > PAIR_CODE_TTL_SECONDS:
        return None
    return int(entry["owner_id"]), str(entry.get("username") or "")


def _now() -> float:
    return time.time()


def register_agent(
    *,
    owner_id: int,
    username: str,
    hostname: str,
    platform_name: str,
    capabilities: list[str] | None = None,
) -> None:
    with _lock:
        session = _agents.get(owner_id)
        if session is None:
            session = AgentSession(
                owner_id=owner_id,
                username=username,
                hostname=hostname,
                platform_name=platform_name,
            )
            _agents[owner_id] = session
        session.username = username
        session.hostname = hostname
        session.platform_name = platform_name
        session.last_seen = _now()
        if capabilities is not None:
            session.capabilities = [str(c).strip().lower() for c in capabilities if str(c).strip()]


def agent_status(owner_id: int) -> dict | None:
    with _lock:
        session = _agents.get(owner_id)
        if not session:
            return None
        if _now() - session.last_seen > AGENT_TTL_SECONDS:
            return None
        return {
            "online": True,
            "hostname": session.hostname,
            "platform": session.platform_name,
            "username": session.username,
            "capabilities": list(session.capabilities) if session.capabilities is not None else None,
        }


def agent_supports(owner_id: int, kind: str) -> bool:
    """capabilities 为 None（旧助手未上报）时默认允许尝试；显式上报则严格匹配。"""
    status = agent_status(owner_id)
    if not status:
        return False
    caps = status.get("capabilities")
    if caps is None:
        return True
    return str(kind).lower() in {str(c).lower() for c in caps}


def is_agent_online(owner_id: int) -> bool:
    return agent_status(owner_id) is not None


def poll_job(owner_id: int, timeout: float = 25.0) -> dict | None:
    with _lock:
        session = _agents.get(owner_id)
        if not session:
            return None
        session.last_seen = _now()
        job_queue = session.job_queue

    try:
        job = job_queue.get(timeout=timeout)
    except Empty:
        return None

    return {
        "job_id": job.job_id,
        "kind": job.kind,
        "platform": job.platform,
        "account_name": job.account_name,
        "owner_id": job.owner_id,
        "account_db_id": job.account_db_id,
        "profile_dir": job.profile_dir,
        "payload": dict(job.payload or {}),
    }


def _get_job(job_id: str, owner_id: int) -> AgentJob | None:
    with _lock:
        job = _jobs.get(job_id)
        if not job or job.owner_id != owner_id:
            return None
        return job


def get_job(job_id: str, owner_id: int) -> AgentJob | None:
    return _get_job(job_id, owner_id)


def push_job_event(job_id: str, owner_id: int, event_type: str, data: str) -> bool:
    job = _get_job(job_id, owner_id)
    if not job or job.done:
        return False
    if event_type == "hint":
        job.status_queue.put(data)
    elif event_type == "qrcode" and data:
        job.status_queue.put(data)
    elif event_type == "status":
        job.status_queue.put(data)
        if data in ("200", "500"):
            job.done = True
    return True


def complete_job(job_id: str, owner_id: int) -> bool:
    job = _get_job(job_id, owner_id)
    if not job or job.done:
        return False
    job.done = True
    _arm_dispatch_cooldown(job)
    job.status_queue.put("200")
    return True


def fail_job(job_id: str, owner_id: int, message: str = "登录失败") -> bool:
    job = _get_job(job_id, owner_id)
    if not job or job.done:
        return False
    job.done = True
    _arm_dispatch_cooldown(job)
    print(f"[login-agent] job {job_id} failed: {message}", flush=True)
    # 先文案后 500，便于 SSE 展示失败原因；500 作为终态
    if message:
        job.status_queue.put(str(message))
    job.status_queue.put("500")
    return True


def _arm_dispatch_cooldown(job: AgentJob) -> None:
    key = (job.owner_id, job.kind, job.account_name)
    with _lock:
        _dispatch_cooldown_until[key] = time.monotonic() + _DISPATCH_COOLDOWN_SECONDS


def has_active_job(
    owner_id: int,
    *,
    kind: str | None = None,
    account_name: str | None = None,
    account_db_id=None,
) -> bool:
    """是否已有未完成任务（防止 SSE 重连重复派发）。"""
    db_id = None if account_db_id in (None, "") else str(account_db_id)
    kind_l = (kind or "").strip().lower() or None
    name = (account_name or "").strip() or None
    with _lock:
        for job in _jobs.values():
            if job.owner_id != owner_id or job.done:
                continue
            if kind_l and job.kind != kind_l:
                continue
            if db_id is not None and job.account_db_id == db_id:
                return True
            if name and job.account_name == name and (kind_l is None or job.kind == kind_l):
                return True
    return False


def _job_watchdog(job: AgentJob) -> None:
    deadline = job.created_at + JOB_TIMEOUT_SECONDS
    while _now() < deadline:
        if job.done:
            return
        time.sleep(1)
    if not job.done:
        fail_job(job.job_id, job.owner_id, "本机登录助手超时")


def dispatch_agent_job(
    *,
    kind: str,
    platform: str,
    account_name: str,
    status_queue: Queue,
    owner_id: int = 1,
    account_db_id=None,
    profile_dir: str = "",
    payload: dict | None = None,
) -> bool:
    if not is_agent_online(owner_id):
        return False

    kind = (kind or "login").strip().lower()
    platform = (platform or "").strip().lower()
    if kind not in ("login", "publish"):
        raise ValueError(f"unsupported job kind: {kind}")
    if not platform:
        raise ValueError("platform required")

    # SSE EventSource 断线重连会再次打 /login，拦截同账号进行中 / 刚结束任务
    if has_active_job(
        owner_id,
        kind=kind,
        account_name=account_name,
        account_db_id=account_db_id,
    ):
        status_queue.put("登录任务进行中，请勿重复提交（若页面卡住请关闭对话框后重试）")
        status_queue.put("500")
        print(
            f"[login-agent] reject duplicate kind={kind} account={account_name} owner={owner_id}",
            flush=True,
        )
        return True

    cool_key = (owner_id, kind, account_name)
    with _lock:
        until = _dispatch_cooldown_until.get(cool_key, 0.0)
    if time.monotonic() < until:
        status_queue.put("登录刚结束，请稍候再试（已阻止重复自动重连）")
        status_queue.put("500")
        print(
            f"[login-agent] reject cooldown kind={kind} account={account_name} owner={owner_id}",
            flush=True,
        )
        return True

    job_id = str(uuid.uuid4())
    db_id = None if account_db_id in (None, "") else str(account_db_id)
    job = AgentJob(
        job_id=job_id,
        kind=kind,
        platform=platform,
        account_name=account_name,
        owner_id=owner_id,
        account_db_id=db_id,
        profile_dir=str(profile_dir or ""),
        status_queue=status_queue,
        payload=dict(payload or {}),
    )

    with _lock:
        _jobs[job_id] = job
        session = _agents.get(owner_id)
        if not session:
            return False
        session.job_queue.put(job)

    if kind == "login":
        status_queue.put("本机助手已接管，即将打开 Chrome…")
    else:
        status_queue.put("本机助手已接管发布任务…")
    proxy_note = ""
    raw_proxy = str((payload or {}).get("proxy_url") or "").strip()
    if raw_proxy:
        try:
            from utils.proxy_url import redact_proxy_url

            proxy_note = f" proxy={redact_proxy_url(raw_proxy)}"
        except Exception:
            proxy_note = " proxy=***"
    print(
        f"[login-agent] dispatched kind={kind} job={job_id} platform={platform} "
        f"account={account_name} profile={profile_dir} owner={owner_id}{proxy_note}",
        flush=True,
    )
    threading.Thread(target=_job_watchdog, args=(job,), daemon=True).start()
    return True


def dispatch_douyin_login_to_agent(
    account_name: str,
    status_queue: Queue,
    owner_id: int = 1,
    account_db_id=None,
    profile_dir: str = "",
) -> bool:
    return dispatch_agent_job(
        kind="login",
        platform="douyin",
        account_name=account_name,
        status_queue=status_queue,
        owner_id=owner_id,
        account_db_id=account_db_id,
        profile_dir=profile_dir or "",
    )
