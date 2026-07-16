from queue import Queue

from myUtils import login_agent_hub as hub


def setup_function():
    hub._agents.clear()
    hub._jobs.clear()
    hub._pair_codes.clear()


def test_dispatch_login_includes_profile_dir():
    hub.register_agent(owner_id=1, username="a", hostname="h", platform_name="Windows")
    q = Queue()
    ok = hub.dispatch_agent_job(
        kind="login",
        platform="xiaohongshu",
        account_name="n1",
        status_queue=q,
        owner_id=1,
        account_db_id="9",
        profile_dir="acc_9",
    )
    assert ok is True
    job = hub.poll_job(1, timeout=0.2)
    assert job is not None
    assert job["platform"] == "xiaohongshu"
    assert job["kind"] == "login"
    assert job["profile_dir"] == "acc_9"
    assert job["account_db_id"] == "9"


def test_douyin_wrapper_still_works():
    hub.register_agent(owner_id=2, username="b", hostname="h2", platform_name="Windows")
    q = Queue()
    ok = hub.dispatch_douyin_login_to_agent(
        account_name="dy",
        status_queue=q,
        owner_id=2,
        account_db_id="3",
        profile_dir="acc_3",
    )
    assert ok is True
    job = hub.poll_job(2, timeout=0.2)
    assert job["platform"] == "douyin"
    assert job["kind"] == "login"
    assert job["profile_dir"] == "acc_3"


def test_dispatch_login_includes_proxy_in_payload():
    hub.register_agent(owner_id=3, username="c", hostname="h3", platform_name="Windows")
    q = Queue()
    ok = hub.dispatch_agent_job(
        kind="login",
        platform="tiktok",
        account_name="tk1",
        status_queue=q,
        owner_id=3,
        account_db_id="11",
        profile_dir="acc_11",
        payload={"proxy_url": "http://u:p@1.2.3.4:8080"},
    )
    assert ok is True
    job = hub.poll_job(3, timeout=0.2)
    assert job["platform"] == "tiktok"
    assert job["payload"]["proxy_url"] == "http://u:p@1.2.3.4:8080"
    assert job["profile_dir"] == "acc_11"
