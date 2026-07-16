import asyncio
import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from queue import Queue
from flask_cors import CORS
from myUtils.auth import check_cookie
from flask import Flask, request, jsonify, Response, render_template, send_from_directory, send_file, g
from werkzeug.utils import secure_filename
from conf import BASE_DIR
from utils.app_auth import (
    authenticate_user,
    create_access_token,
    create_user,
    extract_token_from_request,
    get_user_by_username,
    init_auth_schema,
    login_required,
    resolve_current_user_id,
    verify_access_token,
)
from utils.content_schema import init_content_schema
from myUtils.platform_content_sync import (
    PLATFORM_BY_TYPE,
    SUPPORTED_CONTENT_TYPES,
    run_content_sync,
)
from myUtils.login import get_tencent_cookie, douyin_cookie_gen, get_ks_cookie, xiaohongshu_cookie_gen
from myUtils.login_agent_installer import get_installer_info
from myUtils.login_agent_hub import (
    agent_status,
    complete_job,
    consume_pair_code,
    create_pair_code,
    dispatch_agent_job,
    dispatch_douyin_login_to_agent,
    fail_job,
    get_job,
    poll_job,
    push_job_event,
    register_agent,
)
from myUtils.login_agent_service import persist_cookie_from_agent, persist_douyin_cookie_from_agent
from myUtils.postVideo import post_video_tencent, post_video_DouYin, post_video_ks, post_video_xhs
from myUtils.publish_dispatch import publish_with_runtime

active_queues = {}
_PROXY_SENTINEL = object()
app = Flask(__name__)

init_auth_schema()
init_content_schema()

#允许所有来源跨域访问
CORS(app)

# 限制上传文件大小为160MB
app.config['MAX_CONTENT_LENGTH'] = 160 * 1024 * 1024

# 获取当前目录（假设 index.html 和 assets 在这里）
current_dir = os.path.dirname(os.path.abspath(__file__))

# 处理所有静态资源请求（未来打包用）
@app.route('/assets/<filename>')
def custom_static(filename):
    return send_from_directory(os.path.join(current_dir, 'assets'), filename)

# 处理 favicon.ico 静态资源（未来打包用）
@app.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(current_dir, 'assets'), 'vite.svg')

@app.route('/vite.svg')
def vite_svg():
    return send_from_directory(os.path.join(current_dir, 'assets'), 'vite.svg')

# （未来打包用）
@app.route('/')
def index():  # put application's code here
    return send_from_directory(current_dir, 'index.html')


@app.route('/auth/login', methods=['POST'])
def auth_login():
    data = request.get_json() or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return jsonify({"code": 400, "msg": "用户名和密码不能为空", "data": None}), 400

    user = authenticate_user(username, password)
    if not user:
        return jsonify({"code": 401, "msg": "用户名或密码错误", "data": None}), 401

    token = create_access_token(user["id"], user["username"])
    return jsonify({
        "code": 200,
        "msg": "登录成功",
        "data": {"token": token, "user": user},
    }), 200


@app.route('/auth/register', methods=['POST'])
def auth_register():
    data = request.get_json() or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if len(username) < 3:
        return jsonify({"code": 400, "msg": "用户名至少 3 个字符", "data": None}), 400
    if len(password) < 6:
        return jsonify({"code": 400, "msg": "密码至少 6 位", "data": None}), 400
    if get_user_by_username(username):
        return jsonify({"code": 400, "msg": "用户名已存在", "data": None}), 400

    user_id = create_user(username, password)
    token = create_access_token(user_id, username)
    return jsonify({
        "code": 200,
        "msg": "注册成功",
        "data": {"token": token, "user": {"id": user_id, "username": username}},
    }), 200


@app.route('/auth/me', methods=['GET'])
@login_required
def auth_me():
    from flask import g
    return jsonify({
        "code": 200,
        "msg": "success",
        "data": {
            "id": resolve_current_user_id(),
            "username": getattr(g, "current_username", ""),
        },
    }), 200


@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No file part in the request"
        }), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No selected file"
        }), 400
    try:
        # 保存文件到指定位置
        uuid_v1 = uuid.uuid1()
        print(f"UUID v1: {uuid_v1}")
        safe_name = secure_filename(file.filename)
        if not safe_name:
            return jsonify({"code": 400, "data": None, "msg": "Invalid filename"}), 400
        filepath = Path(BASE_DIR / "videoFile" / f"{uuid_v1}_{safe_name}")
        file.save(filepath)
        return jsonify({"code":200,"msg": "File uploaded successfully", "data": f"{uuid_v1}_{safe_name}"}), 200
    except Exception as e:
        return jsonify({"code":500,"msg": str(e),"data":None}), 500

@app.route('/getFile', methods=['GET'])
def get_file():
    # 获取 filename 参数
    filename = request.args.get('filename')

    if not filename:
        return jsonify({"code": 400, "msg": "filename is required", "data": None}), 400

    # 防止路径穿越攻击
    if '..' in filename or filename.startswith('/'):
        return jsonify({"code": 400, "msg": "Invalid filename", "data": None}), 400

    # 拼接完整路径
    file_path = str(Path(BASE_DIR / "videoFile"))

    # 返回文件
    return send_from_directory(file_path,filename)


@app.route('/uploadSave', methods=['POST'])
def upload_save():
    if 'file' not in request.files:
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No file part in the request"
        }), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "code": 400,
            "data": None,
            "msg": "No selected file"
        }), 400

    # 获取表单中的自定义文件名（可选）
    custom_filename = request.form.get('filename', None)
    if custom_filename:
        filename = secure_filename(custom_filename + "." + file.filename.split('.')[-1])
    else:
        filename = secure_filename(file.filename)
    if not filename:
        return jsonify({"code": 400, "data": None, "msg": "Invalid filename"}), 400

    try:
        # 生成 UUID v1
        uuid_v1 = uuid.uuid1()
        print(f"UUID v1: {uuid_v1}")

        # 构造文件名和路径
        final_filename = f"{uuid_v1}_{filename}"
        filepath = Path(BASE_DIR / "videoFile" / f"{uuid_v1}_{filename}")

        # 保存文件
        file.save(filepath)

        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                                INSERT INTO file_records (filename, filesize, file_path)
            VALUES (?, ?, ?)
                                ''', (filename, round(float(os.path.getsize(filepath)) / (1024 * 1024),2), final_filename))
            conn.commit()
            print("✅ 上传文件已记录")

        return jsonify({
            "code": 200,
            "msg": "File uploaded and saved successfully",
            "data": {
                "filename": filename,
                "filepath": final_filename
            }
        }), 200

    except Exception as e:
        print(f"Upload failed: {e}")
        return jsonify({
            "code": 500,
            "msg": f"upload failed: {e}",
            "data": None
        }), 500

@app.route('/getFiles', methods=['GET'])
def get_all_files():
    try:
        # 使用 with 自动管理数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row  # 允许通过列名访问结果
            cursor = conn.cursor()

            # 查询所有记录
            cursor.execute("SELECT * FROM file_records")
            rows = cursor.fetchall()

            # 将结果转为字典列表，并提取UUID
            data = []
            for row in rows:
                row_dict = dict(row)
                # 从 file_path 中提取 UUID (文件名的第一部分，下划线前)
                if row_dict.get('file_path'):
                    file_path_parts = row_dict['file_path'].split('_', 1)  # 只分割第一个下划线
                    if len(file_path_parts) > 0:
                        row_dict['uuid'] = file_path_parts[0]  # UUID 部分
                    else:
                        row_dict['uuid'] = ''
                else:
                    row_dict['uuid'] = ''
                data.append(row_dict)

            return jsonify({
                "code": 200,
                "msg": "success",
                "data": data
            }), 200
    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("get file failed!"),
            "data": None
        }), 500


@app.route("/getAccounts", methods=['GET'])
@login_required
def getAccounts():
    """快速获取所有账号信息，不进行cookie验证"""
    try:
        owner_id = resolve_current_user_id()
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, type, filePath, userName, status,
                       COALESCE(owner_id, 0),
                       COALESCE(profile_dir, ''),
                       COALESCE(profile_bound_at, ''),
                       COALESCE(proxy_url, ''),
                       COALESCE(proxy_updated_at, '')
                FROM user_info WHERE owner_id = ?
                """,
                (owner_id,),
            )
            rows = cursor.fetchall()
            rows_list = [list(row) for row in rows]

            print("\n📋 当前数据表内容（快速获取）：")
            for row in rows:
                print(row)

            return jsonify(
                {
                    "code": 200,
                    "msg": None,
                    "data": rows_list
                }), 200
    except Exception as e:
        print(f"获取账号列表时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"获取账号列表失败: {str(e)}",
            "data": None
        }), 500


async def _validate_account_cookies(rows_list: list[list], *, headless: bool | None = True) -> list[tuple[list, bool]]:
    results = []
    for row in rows_list:
        try:
            ok = await check_cookie(row[1], row[2], headless=headless)
        except Exception as exc:
            print(f"check_cookie failed id={row[0]} type={row[1]}: {exc}", flush=True)
            ok = False
        results.append((row, ok))
    return results


def _apply_validation_results(cursor, conn, owner_id: int, rows_list: list[list], validated: list[tuple[list, bool]]):
    for row, ok in validated:
        status = 1 if ok else 0
        row[4] = status
        cursor.execute(
            """
            UPDATE user_info
            SET status = ?
            WHERE id = ? AND owner_id = ?
            """,
            (status, row[0], owner_id),
        )
    conn.commit()


@app.route("/getValidAccounts", methods=['GET'])
@login_required
def getValidAccounts():
    """校验当前用户账号 cookie，并回写 status（0/1）。"""
    try:
        owner_id = resolve_current_user_id()
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, type, filePath, userName, status,
                       COALESCE(owner_id, 0),
                       COALESCE(profile_dir, ''),
                       COALESCE(profile_bound_at, ''),
                       COALESCE(proxy_url, ''),
                       COALESCE(proxy_updated_at, '')
                FROM user_info WHERE owner_id = ?
                """,
                (owner_id,),
            )
            rows_list = [list(row) for row in cursor.fetchall()]

        # 同步路由内跑异步校验，避免 async+login_required 返回 coroutine 导致 500
        validated = asyncio.run(_validate_account_cookies(rows_list, headless=True))

        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            cursor = conn.cursor()
            _apply_validation_results(cursor, conn, owner_id, rows_list, validated)

        return jsonify({"code": 200, "msg": None, "data": rows_list}), 200
    except Exception as e:
        print(f"getValidAccounts failed: {e}", flush=True)
        return jsonify({
            "code": 500,
            "msg": f"校验账号失败: {e}",
            "data": None,
        }), 500


@app.route("/checkAccount", methods=["POST"])
@login_required
def check_account():
    """校验单个账号 cookie 状态。"""
    data = request.get_json() or {}
    account_id = data.get("id")
    if not account_id:
        return jsonify({"code": 400, "msg": "id 必填", "data": None}), 400

    owner_id = resolve_current_user_id()
    try:
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            row = cursor.execute(
                "SELECT * FROM user_info WHERE id = ? AND owner_id = ?",
                (account_id, owner_id),
            ).fetchone()
            if not row:
                return jsonify({"code": 404, "msg": "账号不存在", "data": None}), 404
            row_list = list(row)

        ok = asyncio.run(check_cookie(row_list[1], row_list[2], headless=True))
        status = 1 if ok else 0
        row_list[4] = status

        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.execute(
                "UPDATE user_info SET status = ? WHERE id = ? AND owner_id = ?",
                (status, account_id, owner_id),
            )
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "success",
            "data": {
                "valid": bool(ok),
                "account": row_list,
                "status": status,
            },
        }), 200
    except Exception as e:
        print(f"checkAccount failed: {e}", flush=True)
        return jsonify({"code": 500, "msg": f"校验失败: {e}", "data": None}), 500

@app.route('/deleteFile', methods=['GET'])
def delete_file():
    file_id = request.args.get('id')

    if not file_id or not file_id.isdigit():
        return jsonify({
            "code": 400,
            "msg": "Invalid or missing file ID",
            "data": None
        }), 400

    try:
        # 获取数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 查询要删除的记录
            cursor.execute("SELECT * FROM file_records WHERE id = ?", (file_id,))
            record = cursor.fetchone()

            if not record:
                return jsonify({
                    "code": 404,
                    "msg": "File not found",
                    "data": None
                }), 404

            record = dict(record)

            # 获取文件路径并删除实际文件
            file_path = Path(BASE_DIR / "videoFile" / record['file_path'])
            if file_path.exists():
                try:
                    file_path.unlink()  # 删除文件
                    print(f"✅ 实际文件已删除: {file_path}")
                except Exception as e:
                    print(f"⚠️ 删除实际文件失败: {e}")
                    # 即使删除文件失败，也要继续删除数据库记录，避免数据不一致
            else:
                print(f"⚠️ 实际文件不存在: {file_path}")

            # 删除数据库记录
            cursor.execute("DELETE FROM file_records WHERE id = ?", (file_id,))
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "File deleted successfully",
            "data": {
                "id": record['id'],
                "filename": record['filename']
            }
        }), 200

    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("delete failed!"),
            "data": None
        }), 500

@app.route('/deleteAccount', methods=['GET'])
def delete_account():
    account_id = request.args.get('id')

    if not account_id or not account_id.isdigit():
        return jsonify({
            "code": 400,
            "msg": "Invalid or missing account ID",
            "data": None
        }), 400

    account_id = int(account_id)

    try:
        # 获取数据库连接
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()

            # 查询要删除的记录
            cursor.execute("SELECT * FROM user_info WHERE id = ?", (account_id,))
            record = cursor.fetchone()

            if not record:
                return jsonify({
                    "code": 404,
                    "msg": "account not found",
                    "data": None
                }), 404

            record = dict(record)

            # 删除关联的cookie文件
            if record.get('filePath'):
                cookie_file_path = Path(BASE_DIR / "cookiesFile" / record['filePath'])
                if cookie_file_path.exists():
                    try:
                        cookie_file_path.unlink()
                        print(f"✅ Cookie文件已删除: {cookie_file_path}")
                    except Exception as e:
                        print(f"⚠️ 删除Cookie文件失败: {e}")

            # 删除数据库记录
            cursor.execute("DELETE FROM user_info WHERE id = ?", (account_id,))
            conn.commit()

        return jsonify({
            "code": 200,
            "msg": "account deleted successfully",
            "data": None
        }), 200

    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": f"delete failed: {str(e)}",
            "data": None
        }), 500


def _resolve_agent_user():
    payload = verify_access_token(extract_token_from_request() or "")
    if not payload:
        return None
    return payload


@app.route('/login-agent/status', methods=['GET'])
@login_required
def login_agent_status():
    owner_id = resolve_current_user_id()
    status = agent_status(owner_id)
    if not status:
        return jsonify({
            "code": 200,
            "msg": "success",
            "data": {"online": False},
        }), 200
    return jsonify({"code": 200, "msg": "success", "data": status}), 200


@app.route('/login-agent/pair-code', methods=['POST'])
@login_required
def login_agent_pair_code():
    owner_id = resolve_current_user_id()
    username = str(getattr(g, "current_username", "") or "")
    code = create_pair_code(owner_id, username)
    return jsonify({
        "code": 200,
        "msg": "success",
        "data": {"code": code, "expires_in": 600},
    }), 200


@app.route('/login-agent/installer-info', methods=['GET'])
@login_required
def login_agent_installer_info():
    info = get_installer_info()
    if not info["configured"]:
        return jsonify({
            "code": 503,
            "msg": "助手下载地址未配置，请联系管理员设置 LOGIN_AGENT_DOWNLOAD_URL",
            "data": None,
        }), 503
    return jsonify({"code": 200, "msg": "ok", "data": info}), 200


@app.route('/login-agent/installer', methods=['GET'])
@login_required
def login_agent_installer():
    return jsonify({
        "code": 410,
        "msg": "请使用 /login-agent/installer-info 获取 GitHub 下载地址",
        "data": get_installer_info(),
    }), 410


@app.route('/login-agent/register', methods=['POST'])
def login_agent_register():
    body = request.get_json() or {}
    pair = consume_pair_code(str(body.get("code") or ""))
    if not pair:
        return jsonify({"code": 400, "msg": "连接码无效或已过期", "data": None}), 400
    owner_id, username = pair
    register_agent(
        owner_id=owner_id,
        username=username,
        hostname=str(body.get("hostname") or "local"),
        platform_name=str(body.get("platform") or "Windows"),
    )
    token = create_access_token(owner_id, username)
    return jsonify({
        "code": 200,
        "msg": "success",
        "data": {"token": token},
    }), 200


@app.route('/login-agent/heartbeat', methods=['POST'])
def login_agent_heartbeat():
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    body = request.get_json() or {}
    caps = body.get("capabilities")
    if caps is not None and not isinstance(caps, list):
        caps = None
    register_agent(
        owner_id=int(payload["user_id"]),
        username=str(payload.get("username") or ""),
        hostname=str(body.get("hostname") or "local"),
        platform_name=str(body.get("platform") or "Windows"),
        capabilities=caps,
    )
    return jsonify({"code": 200, "msg": "ok", "data": None}), 200


@app.route('/login-agent/poll', methods=['GET'])
def login_agent_poll():
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    owner_id = int(payload["user_id"])
    timeout = min(float(request.args.get("timeout", 25)), 30.0)
    job = poll_job(owner_id, timeout=timeout)
    return jsonify({"code": 200, "msg": "success", "data": {"job": job}}), 200


@app.route('/login-agent/jobs/<job_id>/event', methods=['POST'])
def login_agent_job_event(job_id):
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    body = request.get_json() or {}
    event_type = str(body.get("type") or "hint")
    data = body.get("data", "")
    ok = push_job_event(job_id, int(payload["user_id"]), event_type, str(data))
    if not ok:
        return jsonify({"code": 404, "msg": "任务不存在或已结束", "data": None}), 404
    return jsonify({"code": 200, "msg": "ok", "data": None}), 200


@app.route('/login-agent/jobs/<job_id>/complete', methods=['POST'])
def login_agent_job_complete(job_id):
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    body = request.get_json() or {}
    owner_id = int(payload["user_id"])
    job = get_job(job_id, owner_id)
    if job and job.kind == "publish":
        complete_job(job_id, owner_id)
        return jsonify({"code": 200, "msg": "success", "data": {"runtime": "local_profile"}}), 200

    account_name = str(body.get("account_name") or "").strip()
    account_db_id = body.get("account_db_id")
    cookie_payload = body.get("cookie")
    if not account_name or not isinstance(cookie_payload, dict):
        return jsonify({"code": 400, "msg": "缺少账号名或 cookie", "data": None}), 400

    platform_type_map = {
        "xiaohongshu": 1,
        "tencent": 2,
        "douyin": 3,
        "kuaishou": 4,
        "tiktok": 5,
    }
    platform = str((job.platform if job else body.get("platform")) or "douyin").lower()
    platform_type = platform_type_map.get(platform, 3)

    try:
        cookie_name = persist_cookie_from_agent(
            platform_type=platform_type,
            owner_id=owner_id,
            account_name=account_name,
            account_db_id=account_db_id,
            cookie_payload=cookie_payload,
        )
        complete_job(job_id, owner_id)
        return jsonify({
            "code": 200,
            "msg": "success",
            "data": {"cookie_file": cookie_name},
        }), 200
    except Exception as exc:
        fail_job(job_id, owner_id, str(exc))
        return jsonify({"code": 500, "msg": str(exc), "data": None}), 500


@app.route('/login-agent/jobs/<job_id>/files/<path:name>', methods=['GET'])
def login_agent_job_file(job_id, name):
    """本机助手下载发布任务中的视频/封面（仅允许 payload 声明的文件名）。"""
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    owner_id = int(payload["user_id"])
    job = get_job(job_id, owner_id)
    if not job or job.kind != "publish":
        return jsonify({"code": 404, "msg": "任务不存在", "data": None}), 404
    safe_name = Path(name).name
    allowed = {Path(str(f)).name for f in (job.payload or {}).get("files") or []}
    thumb = Path(str((job.payload or {}).get("thumbnail") or "")).name
    if thumb:
        allowed.add(thumb)
    if safe_name not in allowed:
        return jsonify({"code": 403, "msg": "文件不在任务清单中", "data": None}), 403
    video_dir = (Path(BASE_DIR) / "videoFile").resolve()
    target = (video_dir / safe_name).resolve()
    if video_dir not in target.parents and target != video_dir:
        return jsonify({"code": 403, "msg": "非法路径", "data": None}), 403
    if not target.is_file():
        return jsonify({"code": 404, "msg": "文件不存在", "data": None}), 404
    return send_file(target, as_attachment=True, download_name=safe_name)


@app.route('/login-agent/jobs/<job_id>/cookie', methods=['GET'])
def login_agent_job_cookie(job_id):
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    owner_id = int(payload["user_id"])
    job = get_job(job_id, owner_id)
    if not job or job.kind != "publish":
        return jsonify({"code": 404, "msg": "任务不存在", "data": None}), 404
    cookie_name = Path(str((job.payload or {}).get("cookie_file") or "")).name
    if not cookie_name:
        return jsonify({"code": 404, "msg": "任务未绑定 cookie", "data": None}), 404
    cookies_dir = (Path(BASE_DIR) / "cookiesFile").resolve()
    target = (cookies_dir / cookie_name).resolve()
    if cookies_dir not in target.parents and target != cookies_dir:
        return jsonify({"code": 403, "msg": "非法路径", "data": None}), 403
    if not target.is_file():
        return jsonify({"code": 404, "msg": "cookie 不存在", "data": None}), 404
    return send_file(target, as_attachment=True, download_name=cookie_name)


@app.route('/login-agent/jobs/<job_id>/fail', methods=['POST'])
def login_agent_job_fail(job_id):
    payload = _resolve_agent_user()
    if not payload:
        return jsonify({"code": 401, "msg": "未授权", "data": None}), 401
    body = request.get_json() or {}
    message = str(body.get("message") or "登录失败")
    fail_job(job_id, int(payload["user_id"]), message)
    return jsonify({"code": 200, "msg": "ok", "data": None}), 200


# SSE 登录接口
@app.route('/login')
def login():
    # 1 小红书 2 视频号 3 抖音 4 快手 5 TikTok
    type = request.args.get('type')
    # 账号名
    id = request.args.get('id')
    # 重新登录时传入的数据库主键，避免插出重复账号
    account_db_id = request.args.get('accountId') or request.args.get('account_id')
    proxy_url = request.args.get('proxyUrl') or request.args.get('proxy_url')
    owner_id = resolve_current_user_id(required=False) or 1

    # 模拟一个用于异步通信的队列
    status_queue = Queue()
    active_queues[id] = status_queue

    def on_close():
        print(f"清理队列: {id}")
        del active_queues[id]
    # 启动异步任务线程
    thread = threading.Thread(
        target=run_async_function,
        args=(type, id, status_queue, owner_id, account_db_id, proxy_url),
        daemon=True,
    )
    thread.start()
    response = Response(sse_stream(status_queue,), mimetype='text/event-stream')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Accel-Buffering'] = 'no'  # 关键：禁用 Nginx 缓冲
    response.headers['Content-Type'] = 'text/event-stream'
    response.headers['Connection'] = 'keep-alive'
    return response

@app.route('/postVideo', methods=['POST'])
def postVideo():
    # 获取JSON数据
    data = request.get_json()

    if not data:
        return jsonify({"code": 400, "msg": "请求数据不能为空", "data": None}), 400

    # 从JSON数据中提取fileList和accountList
    file_list = data.get('fileList', [])
    account_list = data.get('accountList', [])
    type = data.get('type')
    title = data.get('title')
    tags = data.get('tags')
    category = data.get('category')
    enableTimer = data.get('enableTimer')
    if category == 0:
        category = None
    productLink = data.get('productLink', '')
    productTitle = data.get('productTitle', '')
    thumbnail_path = data.get('thumbnail', '')
    is_draft = data.get('isDraft', False)  # 新增参数：是否保存为草稿

    videos_per_day = data.get('videosPerDay')
    daily_times = data.get('dailyTimes')
    start_days = data.get('startDays')

    # 参数校验
    if not file_list:
        return jsonify({"code": 400, "msg": "文件列表不能为空", "data": None}), 400
    if not account_list:
        return jsonify({"code": 400, "msg": "账号列表不能为空", "data": None}), 400
    if not type:
        return jsonify({"code": 400, "msg": "平台类型不能为空", "data": None}), 400
    if not title:
        return jsonify({"code": 400, "msg": "标题不能为空", "data": None}), 400

    # 打印获取到的数据（仅作为示例）
    print("File List:", file_list)
    print("Account List:", account_list)

    try:
        owner_id = resolve_current_user_id(required=False) or 1
        result = publish_with_runtime(
            owner_id=owner_id,
            platform_type=int(type),
            title=title,
            file_list=file_list,
            tags=tags,
            account_list=account_list,
            category=category,
            enableTimer=enableTimer,
            videos_per_day=videos_per_day,
            daily_times=daily_times,
            start_days=start_days,
            thumbnail_path=thumbnail_path,
            productLink=productLink,
            productTitle=productTitle,
            is_draft=is_draft,
        )
        runtime = result.get("runtime", "server_fallback")
        if runtime == "agent_required":
            return jsonify(
                {
                    "code": 400,
                    "msg": result.get("error") or "TikTok 发布必须连接本机助手",
                    "data": {"publish_runtime": runtime},
                }
            ), 400
        if runtime == "local_queued":
            msg = "发布任务已派发至本机助手"
        elif runtime == "local_profile":
            msg = "发布任务已提交（本机档案）"
        elif runtime == "mixed":
            msg = "部分账号已本机发布，其余已服务器回退"
        else:
            msg = "发布任务已提交（服务器回退）"
        return jsonify(
            {
                "code": 200,
                "msg": msg,
                "data": {"publish_runtime": runtime},
            }
        ), 200
    except Exception as e:
        print(f"发布视频时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"发布失败: {str(e)}",
            "data": None
        }), 500


@app.route('/updateUserinfo', methods=['POST'])
@login_required
def updateUserinfo():
    data = request.get_json() or {}
    user_id = data.get('id')
    type = data.get('type')
    userName = data.get('userName')
    proxy_url = data.get('proxy_url', data.get('proxyUrl', _PROXY_SENTINEL))
    owner_id = resolve_current_user_id()
    if not user_id:
        return jsonify({"code": 400, "msg": "id 必填", "data": None}), 400
    try:
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            row = cursor.execute(
                "SELECT id FROM user_info WHERE id = ? AND owner_id = ?",
                (user_id, owner_id),
            ).fetchone()
            if not row:
                return jsonify({"code": 404, "msg": "账号不存在", "data": None}), 404

            if type is not None and userName is not None:
                cursor.execute(
                    """
                    UPDATE user_info
                    SET type = ?, userName = ?
                    WHERE id = ? AND owner_id = ?
                    """,
                    (type, userName, user_id, owner_id),
                )
            elif userName is not None:
                cursor.execute(
                    "UPDATE user_info SET userName = ? WHERE id = ? AND owner_id = ?",
                    (userName, user_id, owner_id),
                )

            if proxy_url is not _PROXY_SENTINEL:
                from utils.account_proxy import set_account_proxy

                set_account_proxy(conn, int(user_id), proxy_url)
            else:
                conn.commit()

        return jsonify({
            "code": 200,
            "msg": "account update successfully",
            "data": None
        }), 200

    except ValueError as e:
        return jsonify({"code": 400, "msg": str(e), "data": None}), 400
    except Exception as e:
        return jsonify({
            "code": 500,
            "msg": str("update failed!"),
            "data": None
        }), 500

@app.route('/postVideoBatch', methods=['POST'])
def postVideoBatch():
    data_list = request.get_json()

    if not isinstance(data_list, list):
        return jsonify({"code": 400, "msg": "Expected a JSON array", "data": None}), 400
    for data in data_list:
        # 从JSON数据中提取fileList和accountList
        file_list = data.get('fileList', [])
        account_list = data.get('accountList', [])
        type = data.get('type')
        title = data.get('title')
        tags = data.get('tags')
        category = data.get('category')
        enableTimer = data.get('enableTimer')
        if category == 0:
            category = None
        productLink = data.get('productLink', '')
        productTitle = data.get('productTitle', '')
        is_draft = data.get('isDraft', False)

        videos_per_day = data.get('videosPerDay')
        daily_times = data.get('dailyTimes')
        start_days = data.get('startDays')
        # 打印获取到的数据（仅作为示例）
        print("File List:", file_list)
        print("Account List:", account_list)
        owner_id = resolve_current_user_id(required=False) or 1
        publish_with_runtime(
            owner_id=owner_id,
            platform_type=int(type),
            title=title,
            file_list=file_list,
            tags=tags,
            account_list=account_list,
            category=category,
            enableTimer=enableTimer,
            videos_per_day=videos_per_day,
            daily_times=daily_times,
            start_days=start_days,
            productLink=productLink,
            productTitle=productTitle,
            is_draft=is_draft,
        )
    # 返回响应给客户端
    return jsonify(
        {
            "code": 200,
            "msg": None,
            "data": None
        }), 200

# Cookie文件上传API
@app.route('/uploadCookie', methods=['POST'])
def upload_cookie():
    try:
        if 'file' not in request.files:
            return jsonify({
                "code": 400,
                "msg": "没有找到Cookie文件",
                "data": None
            }), 400

        file = request.files['file']
        if file.filename == '':
            return jsonify({
                "code": 400,
                "msg": "Cookie文件名不能为空",
                "data": None
            }), 400

        if not file.filename.endswith('.json'):
            return jsonify({
                "code": 400,
                "msg": "Cookie文件必须是JSON格式",
                "data": None
            }), 400

        # 获取账号信息
        account_id = request.form.get('id')
        platform = request.form.get('platform')

        if not account_id or not platform:
            return jsonify({
                "code": 400,
                "msg": "缺少账号ID或平台信息",
                "data": None
            }), 400

        # 从数据库获取账号的文件路径
        with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('SELECT filePath FROM user_info WHERE id = ?', (account_id,))
            result = cursor.fetchone()

        if not result:
            return jsonify({
                "code": 500,
                "msg": "账号不存在",
                "data": None
            }), 404

        # 保存上传的Cookie文件到对应路径
        cookie_file_path = Path(BASE_DIR / "cookiesFile" / result['filePath'])
        cookie_file_path.parent.mkdir(parents=True, exist_ok=True)

        file.save(str(cookie_file_path))

        # 更新数据库中的账号信息（可选，比如更新更新时间）
        # 这里可以根据需要添加额外的处理逻辑

        return jsonify({
            "code": 200,
            "msg": "Cookie文件上传成功",
            "data": None
        }), 200

    except Exception as e:
        print(f"上传Cookie文件时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"上传Cookie文件失败: {str(e)}",
            "data": None
        }), 500


# Cookie文件下载API
@app.route('/downloadCookie', methods=['GET'])
def download_cookie():
    try:
        file_path = request.args.get('filePath')
        if not file_path:
            return jsonify({
                "code": 500,
                "msg": "缺少文件路径参数",
                "data": None
            }), 400

        # 验证文件路径的安全性，防止路径遍历攻击
        cookie_file_path = Path(BASE_DIR / "cookiesFile" / file_path).resolve()
        base_path = Path(BASE_DIR / "cookiesFile").resolve()

        if not cookie_file_path.is_relative_to(base_path):
            return jsonify({
                "code": 500,
                "msg": "非法文件路径",
                "data": None
            }), 400

        if not cookie_file_path.exists():
            return jsonify({
                "code": 500,
                "msg": "Cookie文件不存在",
                "data": None
            }), 404

        # 返回文件
        return send_from_directory(
            directory=str(cookie_file_path.parent),
            path=cookie_file_path.name,
            as_attachment=True
        )

    except Exception as e:
        print(f"下载Cookie文件时出错: {str(e)}")
        return jsonify({
            "code": 500,
            "msg": f"下载Cookie文件失败: {str(e)}",
            "data": None
        }), 500



@app.route("/content/sync", methods=["POST"])
@login_required
def content_sync():
    data = request.get_json() or {}
    account_id = data.get("account_id")
    limit = int(data.get("limit") or 20)
    limit = max(1, min(limit, 20))
    if not account_id:
        return jsonify({"code": 400, "msg": "account_id 必填", "data": None}), 400

    owner_id = resolve_current_user_id()
    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        acc = conn.execute(
            "SELECT * FROM user_info WHERE id=? AND owner_id=?",
            (account_id, owner_id),
        ).fetchone()
        if not acc:
            return jsonify({"code": 404, "msg": "账号不存在", "data": None}), 404
        account_type = int(acc["type"])
        platform = PLATFORM_BY_TYPE.get(account_type)
        if platform is None or account_type not in SUPPORTED_CONTENT_TYPES:
            return jsonify({
                "code": 400,
                "msg": "暂不支持该平台作品同步（支持：小红书/视频号/抖音/快手）",
                "data": None,
            }), 400
        running = conn.execute(
            """
            SELECT id FROM content_sync_jobs
            WHERE account_id=? AND status IN ('pending','running')
            ORDER BY id DESC LIMIT 1
            """,
            (account_id,),
        ).fetchone()
        if running:
            return jsonify({
                "code": 409,
                "msg": "该账号已有同步任务进行中",
                "data": {"job_id": running["id"]},
            }), 409
        cur = conn.execute(
            """
            INSERT INTO content_sync_jobs
            (owner_id, account_id, platform, status, requested_limit, created_at)
            VALUES (?, ?, ?, 'pending', ?, datetime('now','localtime'))
            """,
            (owner_id, account_id, platform, limit),
        )
        job_id = cur.lastrowid
        conn.commit()

    threading.Thread(target=run_content_sync, args=(job_id,), daemon=True).start()
    return jsonify({
        "code": 200,
        "msg": "同步任务已创建",
        "data": {"job_id": job_id, "status": "pending", "platform": platform},
    }), 200


@app.route("/content/sync/<int:job_id>", methods=["GET"])
@login_required
def content_sync_job(job_id: int):
    owner_id = resolve_current_user_id()
    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        job = conn.execute(
            "SELECT * FROM content_sync_jobs WHERE id=? AND owner_id=?",
            (job_id, owner_id),
        ).fetchone()
        if not job:
            return jsonify({"code": 404, "msg": "任务不存在", "data": None}), 404
        data = dict(job)
    return jsonify({"code": 200, "msg": "success", "data": data}), 200


@app.route("/content/works", methods=["GET"])
@login_required
def content_works_list():
    owner_id = resolve_current_user_id()
    account_id = request.args.get("account_id", type=int)
    platform = (request.args.get("platform") or "").strip().lower() or None
    page = max(1, request.args.get("page", default=1, type=int))
    page_size = min(50, max(1, request.args.get("page_size", default=20, type=int)))
    offset = (page - 1) * page_size

    where = ["w.owner_id=?"]
    params: list = [owner_id]
    if account_id:
        where.append("w.account_id=?")
        params.append(account_id)
    if platform:
        where.append("w.platform=?")
        params.append(platform)
    where_sql = " AND ".join(where)

    count_sql = f"SELECT COUNT(*) AS c FROM content_works w WHERE {where_sql}"
    list_sql = f"""
        SELECT w.*, u.userName AS account_name
        FROM content_works w
        LEFT JOIN user_info u ON u.id = w.account_id
        WHERE {where_sql}
        ORDER BY w.publish_time DESC, w.id DESC
        LIMIT ? OFFSET ?
    """
    list_params = (*params, page_size, offset)

    with sqlite3.connect(Path(BASE_DIR / "db" / "database.db")) as conn:
        conn.row_factory = sqlite3.Row
        total = conn.execute(count_sql, params).fetchone()["c"]
        rows = conn.execute(list_sql, list_params).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        for key in ("raw_metrics_json", "raw_item_json"):
            if d.get(key):
                try:
                    d[key.replace("_json", "")] = json.loads(d[key])
                except Exception:
                    d[key.replace("_json", "")] = {}
        items.append(d)

    return jsonify({
        "code": 200,
        "msg": "success",
        "data": {"list": items, "total": total, "page": page, "page_size": page_size},
    }), 200


@app.route("/content/cover", methods=["GET"])
def content_cover_proxy():
    """Proxy platform CDN covers (no auth) so browser bypasses broken system proxy / hotlink."""
    from myUtils.cover_proxy import fetch_cover_bytes, is_allowed_cover_url

    url = (request.args.get("url") or "").strip()
    if not url or not is_allowed_cover_url(url):
        return jsonify({"code": 400, "msg": "非法封面地址", "data": None}), 400
    try:
        data, content_type = fetch_cover_bytes(url)
    except Exception as exc:
        print(f"[cover-proxy] fail: {exc}", flush=True)
        return jsonify({"code": 502, "msg": "封面拉取失败", "data": None}), 502
    return Response(
        data,
        status=200,
        mimetype=content_type.split(";")[0].strip() or "image/jpeg",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Access-Control-Allow-Origin": "*",
        },
    )


# 包装函数：在线程中运行异步函数
_PLATFORM_BY_TYPE = {
    "1": "xiaohongshu",
    "2": "tencent",
    "3": "douyin",
    "4": "kuaishou",
    "5": "tiktok",
}


def run_async_function(type, id, status_queue, owner_id=1, account_db_id=None, proxy_url=None):
    try:
        from myUtils.login import ensure_account_for_login
        from utils.proxy_url import redact_proxy_url

        platform = _PLATFORM_BY_TYPE.get(str(type))
        if not platform:
            status_queue.put("500")
            return

        try:
            account_id, profile_dir, stored_proxy = ensure_account_for_login(
                platform_type=int(type),
                account_name=id,
                owner_id=owner_id,
                account_db_id=account_db_id,
                proxy_url=proxy_url,
            )
        except Exception as exc:
            print(f"[login-thread] ensure account failed: {exc}", flush=True)
            status_queue.put(str(exc) or "账号准备失败")
            status_queue.put("500")
            return

        payload = {}
        if stored_proxy:
            payload["proxy_url"] = stored_proxy
            print(
                f"[login-thread] proxy={redact_proxy_url(stored_proxy)} type={type}",
                flush=True,
            )

        if dispatch_agent_job(
            kind="login",
            platform=platform,
            account_name=id,
            status_queue=status_queue,
            owner_id=owner_id,
            account_db_id=str(account_id),
            profile_dir=profile_dir,
            payload=payload,
        ):
            return

        status_queue.put("请先连接本机助手（账号管理页点「连接助手」）")
        status_queue.put("500")
    except Exception as exc:
        print(f"[login-thread] type={type} failed: {exc}", flush=True)
        try:
            status_queue.put("500")
        except Exception:
            pass

# SSE 流生成器函数
def _format_sse_message(msg) -> str:
    text = "" if msg is None else str(msg)
    # 避免 payload 内含换行时破坏 SSE 帧
    lines = text.splitlines() or [""]
    return "".join(f"data: {line}\n" for line in lines) + "\n"


def sse_stream(status_queue):
    idle_ticks = 0
    while True:
        if not status_queue.empty():
            msg = status_queue.get()
            yield _format_sse_message(msg)
            idle_ticks = 0
            # 终态后结束流，避免 EventSource 挂起后异常重连重复派发 /login
            if str(msg) in ("200", "500"):
                return
        else:
            idle_ticks += 1
            # 每 15 秒发 keepalive，避免 Nginx 600s 读超时断开长连接
            if idle_ticks >= 150:
                yield ": keepalive\n\n"
                idle_ticks = 0
            time.sleep(0.1)

if __name__ == '__main__':
    app.run(host='0.0.0.0' ,port=5409)
