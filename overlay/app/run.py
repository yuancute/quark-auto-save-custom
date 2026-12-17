# !/usr/bin/env python3
# -*- coding: utf-8 -*-
from flask import (
    json,
    Flask,
    url_for,
    session,
    jsonify,
    request,
    redirect,
    Response,
    render_template,
    send_from_directory,
    stream_with_context,
)
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from concurrent.futures import ThreadPoolExecutor, as_completed
from sdk.cloudsaver import CloudSaver
from sdk.pansou import PanSou
from datetime import timedelta
import subprocess
import requests
import hashlib
import logging
import time
import traceback
import base64
import sys
import os
import re

parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, parent_dir)
from quark_auto_save import (
    Quark, Config, MagicRename, get_selected_fids, is_file_selected,
    task_file_candidates,
)
from regex_presets import preset_catalog, recommend_rule, preview_rule
from transfer_preview import simulate_transfer_plan
from media_filters import (
    detect_available_languages,
    filter_task_files,
    has_smart_rules,
    should_enter_subdir,
    validate_task_filters,
)

print(
    r"""
   ____    ___   _____
  / __ \  /   | / ___/
 / / / / / /| | \__ \
/ /_/ / / ___ |___/ /
\___\_\/_/  |_/____/

-- Quark-Auto-Save --
 """
)
sys.stdout.flush()


def get_app_ver():
    """获取应用版本"""
    try:
        with open("build.json", "r") as f:
            build_info = json.loads(f.read())
            BUILD_SHA = build_info["BUILD_SHA"]
            BUILD_TAG = build_info["BUILD_TAG"]
    except Exception as e:
        BUILD_SHA = os.getenv("BUILD_SHA", "")
        BUILD_TAG = os.getenv("BUILD_TAG", "")
    if BUILD_TAG[:1] == "v":
        return BUILD_TAG
    elif BUILD_SHA:
        return f"{BUILD_TAG}({BUILD_SHA[:7]})"
    else:
        return "dev"


# 文件路径
PYTHON_PATH = "python3" if os.path.exists("/usr/bin/python3") else "python"
SCRIPT_PATH = os.environ.get("SCRIPT_PATH", "./quark_auto_save.py")
CONFIG_PATH = os.environ.get("CONFIG_PATH", "./config/quark_config.json")
PLUGIN_FLAGS = os.environ.get("PLUGIN_FLAGS", "")
DEBUG = os.environ.get("DEBUG", "false").lower() == "true"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = os.environ.get("PORT", 5005)
TASK_TIMEOUT = int(os.environ.get("TASK_TIMEOUT", 1800))

config_data = {}
task_plugins_config_default = {}

app = Flask(__name__)
app.config["APP_VERSION"] = get_app_ver()
app.secret_key = "ca943f6db6dd34823d36ab08d8d6f65d"
app.config["SESSION_COOKIE_NAME"] = "QUARK_AUTO_SAVE_SESSION"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=31)
app.json.ensure_ascii = False
app.json.sort_keys = False
app.jinja_env.variable_start_string = "[["
app.jinja_env.variable_end_string = "]]"

scheduler = BackgroundScheduler()
logging.basicConfig(
    level=logging.DEBUG if DEBUG else logging.INFO,
    format="[%(asctime)s][%(levelname)s] %(message)s",
    datefmt="%m-%d %H:%M:%S",
)
# 过滤werkzeug日志输出
if not DEBUG:
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    logging.getLogger("apscheduler").setLevel(logging.ERROR)
    sys.modules["flask.cli"].show_server_banner = lambda *x: None


def gen_md5(string):
    md5 = hashlib.md5()
    md5.update(string.encode("utf-8"))
    return md5.hexdigest()


def get_login_token():
    username = config_data["webui"]["username"]
    password = config_data["webui"]["password"]
    return gen_md5(f"token{username}{password}+-*/")[8:24]


def is_login():
    login_token = get_login_token()
    if session.get("token") == login_token or request.args.get("token") == login_token:
        return True
    else:
        return False


# 设置icon
@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        os.path.join(app.root_path, "static"),
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
    )


# 登录页面
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = config_data["webui"]["username"]
        password = config_data["webui"]["password"]
        # 验证用户名和密码
        if (username == request.form.get("username")) and (
            password == request.form.get("password")
        ):
            logging.info(f">>> 用户 {username} 登录成功")
            session.permanent = True
            session["token"] = get_login_token()
            return redirect(url_for("index"))
        else:
            logging.info(f">>> 用户 {username} 登录失败")
            return render_template("login.html", message="登录失败")

    if is_login():
        return redirect(url_for("index"))
    return render_template("login.html", error=None)


# 退出登录
@app.route("/logout")
def logout():
    session.pop("token", None)
    return redirect(url_for("login"))


# 管理页面
@app.route("/")
def index():
    if not is_login():
        return redirect(url_for("login"))
    return render_template(
        "index.html", version=app.config["APP_VERSION"], plugin_flags=PLUGIN_FLAGS
    )


# 获取配置数据
@app.route("/data")
def get_data():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    data = Config.read_json(CONFIG_PATH)
    del data["webui"]
    data["api_token"] = get_login_token()
    data["task_plugins_config_default"] = task_plugins_config_default
    return jsonify({"success": True, "data": data})


@app.route("/regex_presets")
def get_regex_presets():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"}), 401
    return jsonify({"success": True, "data": preset_catalog()})


def regex_request_data():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("请提供 JSON 文件列表")
    if not isinstance(data.get("taskname", ""), str):
        raise ValueError("任务名须为文本")
    if not isinstance(data.get("magic_regex", {}), dict):
        raise ValueError("正则变量须为对象")
    if not isinstance(data.get("hint", ""), str):
        raise ValueError("文件类型须为文本")
    if not isinstance(data.get("subdir_path", ""), str):
        raise ValueError("子目录路径须为文本")
    if "task" in data and data["task"] is not None:
        if not isinstance(data["task"], dict):
            raise ValueError("任务筛选条件须为对象")
        validate_task_filters(data["task"])
    return data


@app.route("/regex_recommend", methods=["POST"])
def recommend_regex():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"}), 401
    try:
        data = regex_request_data()
        result = recommend_rule(
            data.get("files", []),
            data.get("taskname", ""),
            data.get("magic_regex", {}),
            MagicRename,
            data.get("hint", ""),
            subdir_path=data.get("subdir_path", ""),
            task=data.get("task"),
        )
        return jsonify({"success": True, "data": result})
    except (re.error, ValueError, TypeError) as error:
        return jsonify({"success": False, "message": str(error)}), 400


@app.route("/regex_preview", methods=["POST"])
def preview_regex_rule():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"}), 401
    try:
        data = regex_request_data()
        pattern, replace = data.get("pattern", ""), data.get("replace", "")
        if not isinstance(pattern, str) or not isinstance(replace, str):
            raise ValueError("匹配和替换表达式须为文本")
        renamer = MagicRename(data.get("magic_regex", {}))
        if pattern in renamer.magic_regex:
            definition = renamer.magic_regex[pattern]
            if not isinstance(definition, dict) or not isinstance(definition.get("pattern"), str) or not isinstance(definition.get("replace", ""), str):
                raise ValueError("所选正则变量须包含文本形式的匹配和替换表达式")
            if "replace" not in definition:
                renamer.magic_regex[pattern] = {**definition, "replace": ""}
        pattern, replace = renamer.magic_regex_conv(pattern, replace)
        result = preview_rule(
            data.get("files", []),
            data.get("taskname") or "任务名",
            {"pattern": pattern, "replace": replace},
            MagicRename,
            subdir_path=data.get("subdir_path", ""),
            task=data.get("task"),
        )
        return jsonify({"success": True, "data": result})
    except (re.error, ValueError, TypeError, IndexError) as error:
        return jsonify({"success": False, "message": str(error)}), 400


def validate_tasklist(tasklist):
    if not isinstance(tasklist, list) or any(not isinstance(task, dict) for task in tasklist):
        raise ValueError("任务列表须为对象数组")
    for task in tasklist:
        get_selected_fids(task)
        validate_task_filters(task)


# 更新数据
@app.route("/update", methods=["POST"])
def update():
    global config_data
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    payload = request.get_json(silent=True)
    try:
        if not isinstance(payload, dict):
            raise ValueError("请提供 JSON 配置对象")
        if "tasklist" in payload:
            validate_tasklist(payload["tasklist"])
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    # 使用允许列表防止批量赋值攻击
    allowed_keys = ["cookie", "crontab", "push_config", "tasklist",
                    "magic_regex", "plugins", "source"]
    for key, value in payload.items():
        if key in allowed_keys:
            config_data.update({key: value})
    Config.write_json(CONFIG_PATH, config_data)
    # 重新加载任务
    if reload_tasks():
        logging.info(f">>> 配置更新成功")
        return jsonify({"success": True, "message": "配置更新成功"})
    else:
        logging.info(f">>> 配置更新失败")
        return jsonify({"success": False, "message": "配置更新失败"})


# 处理运行脚本请求
@app.route("/run_script_now", methods=["POST"])
def run_script_now():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    tasklist = request.json.get("tasklist", [])
    try:
        validate_tasklist(tasklist)
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    command = [PYTHON_PATH, "-u", SCRIPT_PATH, CONFIG_PATH]
    logging.info(
        f">>> 手动运行任务 [{tasklist[0].get('taskname') if len(tasklist)>0 else 'ALL'}] 开始执行..."
    )

    def generate_output():
        # 设置环境变量
        process_env = os.environ.copy()
        process_env["PYTHONIOENCODING"] = "utf-8"
        if request.json.get("quark_test"):
            process_env["QUARK_TEST"] = "true"
            process_env["COOKIE"] = json.dumps(
                request.json.get("cookie", []), ensure_ascii=False
            )
            process_env["PUSH_CONFIG"] = json.dumps(
                request.json.get("push_config", {}), ensure_ascii=False
            )
        if tasklist:
            process_env["TASKLIST"] = json.dumps(tasklist, ensure_ascii=False)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=process_env,
        )
        try:
            for line in iter(process.stdout.readline, ""):
                logging.info(line.strip())
                yield f"data: {line}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            process.stdout.close()
            process.wait()

    return Response(
        stream_with_context(generate_output()),
        content_type="text/event-stream;charset=utf-8",
    )


@app.route("/task_suggestions")
def get_task_suggestions():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    query = request.args.get("q", "").lower()
    deep = request.args.get("d", "").lower()
    net_data = config_data.get("source", {}).get("net", {})
    cs_data = config_data.get("source", {}).get("cloudsaver", {})
    ps_data = config_data.get("source", {}).get("pansou", {})

    def net_search():
        if str(net_data.get("enable", "true")).lower() != "false":
            base_url = base64.b64decode("aHR0cHM6Ly9zLjkxNzc4OC54eXo=").decode()
            url = f"{base_url}/task_suggestions?q={query}&d={deep}"
            try:
                response = requests.get(url, timeout=10)
                response.raise_for_status()
                result = response.json()
                if isinstance(result, list):
                    return result
                logging.warning("网络公开搜索返回了非列表数据")
            except (requests.exceptions.RequestException, ValueError) as e:
                logging.warning(f"网络公开搜索失败: {e}")
        return []

    def cs_search():
        if (
            cs_data.get("server")
            and cs_data.get("username")
            and cs_data.get("password")
        ):
            cs = CloudSaver(cs_data.get("server"))
            cs.set_auth(
                cs_data.get("username", ""),
                cs_data.get("password", ""),
                cs_data.get("token", ""),
            )
            search = cs.auto_login_search(query)
            if search.get("success"):
                if search.get("new_token"):
                    cs_data["token"] = search.get("new_token")
                    Config.write_json(CONFIG_PATH, config_data)
                search_results = cs.clean_search_results(search.get("data"))
                return search_results
        return []

    def ps_search():
        if ps_data.get("server"):
            ps = PanSou(ps_data.get("server"))
            return ps.search(query, deep == "1")
        return []

    try:
        search_results = []
        with ThreadPoolExecutor(max_workers=3) as executor:
            features = {
                executor.submit(net_search): "网络公开搜索",
                executor.submit(cs_search): "CloudSaver",
                executor.submit(ps_search): "PanSou",
            }
            for future in as_completed(features):
                source_name = features[future]
                try:
                    result = future.result()
                except Exception as e:
                    logging.warning(f"{source_name}搜索异常: {e}")
                    continue
                if isinstance(result, list):
                    search_results.extend(result)
                else:
                    logging.warning(f"{source_name}返回了非列表数据")

        # 按时间排序并去重
        results = []
        link_array = []
        search_results.sort(key=lambda x: x.get("datetime", ""), reverse=True)
        for item in search_results:
            url = item.get("shareurl", "")
            if url != "" and url not in link_array:
                link_array.append(url)
                results.append(item)

        return jsonify({"success": True, "data": results})
    except Exception as e:
        return jsonify({"success": True, "message": f"error: {str(e)}"})


@app.route("/get_share_detail", methods=["POST"])
def get_share_detail():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    task = request.json.get("task", {})
    try:
        if not isinstance(task, dict):
            raise ValueError("任务须为对象")
        get_selected_fids(task)
        validate_task_filters(task)
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400
    shareurl = request.json.get("shareurl", "")
    stoken = request.json.get("stoken", "")
    account = Quark()
    pwd_id, passcode, pdir_fid, paths = account.extract_url(shareurl)
    if not stoken:
        get_stoken = account.get_stoken(pwd_id, passcode)
        if get_stoken.get("status") == 200:
            stoken = get_stoken["data"]["stoken"]
        else:
            return jsonify(
                {"success": False, "data": {"error": get_stoken.get("message")}}
            )
    share_detail = account.get_detail(
        pwd_id, stoken, pdir_fid, _fetch_share=1, fetch_share_full_path=1
    )

    if share_detail.get("code") != 0:
        return jsonify(
            {"success": False, "data": {"error": share_detail.get("message")}}
        )

    data = share_detail["data"]
    data["paths"] = [
        {"fid": i["fid"], "name": i["file_name"]}
        for i in share_detail["data"].get("full_path", [])
    ] or paths
    data["stoken"] = stoken

    # 正则处理预览
    def preview_regex(data):
        task = request.json.get("task", {})
        selected_fids = get_selected_fids(task)
        available = {file["fid"] for file in data["list"] if not file["dir"]}
        data["selected_missing_fids"] = sorted(selected_fids - available)
        for file in data["list"]:
            file["file_selected"] = is_file_selected(file, selected_fids)
        subdir_path = (
            "/" + "/".join(p.get("name", "") for p in data.get("paths", []) if p.get("name"))
            if data.get("paths")
            else ""
        )
        magic_regex = request.json.get("magic_regex", {})
        mr = MagicRename(magic_regex)
        mr.set_taskname(task.get("taskname", ""))
        mr.set_subdir(subdir_path)
        cookies = Config.get_cookies(config_data.get("cookie")) or [""]
        account = Quark(cookies[0])
        get_fids = account.get_fids([task.get("savepath", "")])
        if get_fids:
            dir_file_list = account.ls_dir(get_fids[0]["fid"])["data"]["list"]
            dir_filename_list = [dir_file["file_name"] for dir_file in dir_file_list]
        else:
            dir_file_list = []
            dir_filename_list = []

        pattern, replace = mr.magic_regex_conv(
            task.get("pattern", ""), task.get("replace", "")
        )
        candidates = task_file_candidates(data["list"], task)
        smart_mode = has_smart_rules(task)
        if smart_mode:
            candidates = filter_task_files(candidates, task, subdir_path=subdir_path)
        rename_files = []
        for share_file in candidates:
            if share_file["dir"] and smart_mode:
                if should_enter_subdir(share_file["file_name"], task, subdir_path):
                    share_file["file_name_re"] = share_file["file_name"]
                continue
            search_pattern = (
                task["update_subdir"]
                if share_file["dir"] and task.get("update_subdir")
                else pattern
            )
            if re.search(search_pattern, share_file["file_name"]):
                # 文件名重命名，目录不重命名
                file_name_re = (
                    share_file["file_name"]
                    if share_file["dir"]
                    else mr.sub(pattern, replace, share_file["file_name"])
                )
                if file_name_saved := mr.is_exists(
                    file_name_re,
                    dir_filename_list,
                    (task.get("ignore_extension") and not share_file["dir"]),
                ):
                    share_file["file_name_saved"] = file_name_saved
                else:
                    share_file["file_name_re"] = file_name_re
                    rename_files.append(share_file)

        # 文件列表排序
        if re.search(r"\{I+\}", replace):
            mr.set_dir_file_list(dir_file_list, replace)
            mr.sort_file_list(rename_files)

    data["detected_languages"] = detect_available_languages(data.get("list") or [])

    if request.json.get("task"):
        try:
            preview_regex(data)
        except (re.error, ValueError, IndexError, KeyError, TypeError, requests.exceptions.RequestException):
            data["regex_error"] = "当前规则无法预览，可按文件名重新选择规则。"

    return jsonify({"success": True, "data": data})


_ALIST_MOUNT_CACHE = {"key": None, "mount_path": "", "expires": 0.0}


def _resolve_alist_save_mount_path():
    alist_cfg = (config_data.get("plugins") or {}).get("alist_sync") or {}
    url = str(alist_cfg.get("url") or "").rstrip("/")
    token = str(alist_cfg.get("token") or "")
    storage_id = str(alist_cfg.get("save_storage_id") or "")
    if not url or not token or not storage_id or storage_id == "0":
        return ""
    cache_key = (url, storage_id)
    now = time.time()
    if _ALIST_MOUNT_CACHE["key"] == cache_key and now < _ALIST_MOUNT_CACHE["expires"]:
        return _ALIST_MOUNT_CACHE["mount_path"]
    mount_path = ""
    try:
        resp = requests.get(
            f"{url}/api/admin/storage/get",
            headers={"Authorization": token},
            params={"id": storage_id},
            timeout=2,
        )
        if resp.status_code == 200:
            body = resp.json()
            if isinstance(body, dict) and body.get("code") == 200:
                storage = body.get("data") or {}
                mount_path = str(storage.get("mount_path") or "")
    except Exception:
        mount_path = ""
    _ALIST_MOUNT_CACHE.update({"key": cache_key, "mount_path": mount_path, "expires": now + 60.0})
    return mount_path


@app.route("/preview_transfer_plan", methods=["POST"])
def preview_transfer_plan():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"}), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"success": False, "message": "请求体须为 JSON 对象"}), 400
    task = payload.get("task", {})
    magic_regex = payload.get("magic_regex", {})
    shareurl = payload.get("shareurl", "") or (task.get("shareurl", "") if isinstance(task, dict) else "")
    stoken = payload.get("stoken", "")
    req_pdir_fid = payload.get("pdir_fid", "")
    try:
        if not isinstance(task, dict):
            raise ValueError("任务须为对象")
        if not isinstance(magic_regex, dict):
            raise ValueError("魔法匹配配置须为对象")
        if not isinstance(shareurl, str) or not shareurl.strip():
            raise ValueError("请先填写分享链接")
        get_selected_fids(task)
        validate_task_filters(task)
    except ValueError as error:
        return jsonify({"success": False, "message": str(error)}), 400

    account = Quark()
    pwd_id, passcode, url_pdir_fid, _ = account.extract_url(shareurl)
    if not pwd_id:
        return jsonify({"success": False, "message": "无法解析分享链接"}), 400
    if not stoken:
        get_stoken = account.get_stoken(pwd_id, passcode)
        if get_stoken.get("status") == 200:
            stoken = get_stoken["data"]["stoken"]
        else:
            return jsonify({"success": False, "message": get_stoken.get("message") or "获取分享信息失败"}), 400

    root_fid = req_pdir_fid if isinstance(req_pdir_fid, str) and req_pdir_fid and req_pdir_fid != "0" else (url_pdir_fid or "")

    def fetch_dir(fid):
        detail = account.get_detail(pwd_id, stoken, fid or "")
        if not isinstance(detail, dict) or detail.get("code") != 0:
            raise ValueError((detail or {}).get("message") or "读取分享目录失败")
        return (detail.get("data") or {}).get("list") or []

    try:
        nas_mount_path = _resolve_alist_save_mount_path()
        plan = simulate_transfer_plan(
            fetch_dir_fn=fetch_dir,
            task=task,
            rename_class=MagicRename,
            magic_regex=magic_regex,
            root_pdir_fid=root_fid,
            nas_mount_path=nas_mount_path,
        )
        plan["stoken"] = stoken
        return jsonify({"success": True, "data": plan})
    except (re.error, ValueError, TypeError, KeyError, IndexError) as error:
        return jsonify({"success": False, "message": str(error)}), 400


@app.route("/get_savepath_detail")
def get_savepath_detail():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    account = Quark(config_data["cookie"][0])
    paths = []
    if path := request.args.get("path"):
        path = re.sub(r"/+", "/", path)
        if path == "/":
            fid = 0
        else:
            dir_names = path.split("/")
            if dir_names[0] == "":
                dir_names.pop(0)
            path_fids = []
            current_path = ""
            for dir_name in dir_names:
                current_path += "/" + dir_name
                path_fids.append(current_path)
            if get_fids := account.get_fids(path_fids):
                fid = get_fids[-1]["fid"]
                paths = [
                    {"fid": get_fid["fid"], "name": dir_name}
                    for get_fid, dir_name in zip(get_fids, dir_names)
                ]
            else:
                return jsonify({"success": False, "data": {"error": "获取fid失败"}})
    else:
        fid = request.args.get("fid", "0")
    file_list = {
        "list": account.ls_dir(fid)["data"]["list"],
        "paths": paths,
    }
    return jsonify({"success": True, "data": file_list})


@app.route("/delete_file", methods=["POST"])
def delete_file():
    if not is_login():
        return jsonify({"success": False, "message": "未登录"})
    account = Quark(config_data["cookie"][0])
    if fid := request.json.get("fid"):
        response = account.delete([fid])
    else:
        response = {"success": False, "message": "缺失必要字段: fid"}
    return jsonify(response)


# 添加任务接口
@app.route("/api/add_task", methods=["POST"])
def add_task():
    global config_data
    # 验证token
    if not is_login():
        return jsonify({"success": False, "code": 1, "message": "未登录"}), 401
    # 必选字段
    request_data = request.json
    try:
        if not isinstance(request_data, dict):
            raise ValueError("请提供 JSON 任务对象")
        get_selected_fids(request_data)
        validate_task_filters(request_data)
    except ValueError as error:
        return jsonify({"success": False, "code": 2, "message": str(error)}), 400
    required_fields = ["taskname", "shareurl", "savepath"]
    for field in required_fields:
        if field not in request_data or not request_data[field]:
            return (
                jsonify(
                    {"success": False, "code": 2, "message": f"缺少必要字段: {field}"}
                ),
                400,
            )
    if not request_data.get("addition"):
        request_data["addition"] = task_plugins_config_default
    # 添加任务
    config_data["tasklist"].append(request_data)
    Config.write_json(CONFIG_PATH, config_data)
    logging.info(f">>> 通过API添加任务: {request_data['taskname']}")
    return jsonify(
        {"success": True, "code": 0, "message": "任务添加成功", "data": request_data}
    )


# 定时任务执行的函数
def run_python(args):
    logging.info(f">>> 定时运行任务")
    try:
        result = subprocess.run(
            f"{PYTHON_PATH} {args}",
            shell=True,
            timeout=TASK_TIMEOUT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        # 输出执行日志
        if result.stdout:
            for line in result.stdout.strip().split("\n"):
                if line.strip():
                    logging.info(line)

        if result.returncode == 0:
            logging.info(f">>> 任务执行成功")
        else:
            logging.error(f">>> 任务执行失败，返回码: {result.returncode}")
            if result.stderr:
                logging.error(f"错误信息: {result.stderr[:500]}")
    except subprocess.TimeoutExpired as e:
        logging.error(f">>> 任务执行超时(>{TASK_TIMEOUT}s)，强制终止")
    except Exception as e:
        logging.error(f">>> 任务执行异常: {str(e)}")
        logging.error(traceback.format_exc())
    finally:
        # 确保函数能够正常返回
        logging.debug(f">>> run_python 函数执行完成")


# 重新加载任务
def reload_tasks():
    # 读取定时规则
    if crontab := config_data.get("crontab"):
        if scheduler.state == 1:
            scheduler.pause()  # 暂停调度器
        trigger = CronTrigger.from_crontab(crontab)
        scheduler.remove_all_jobs()
        scheduler.add_job(
            run_python,
            trigger=trigger,
            args=[f"{SCRIPT_PATH} {CONFIG_PATH}"],
            id=SCRIPT_PATH,
            max_instances=1,  # 最多允许1个实例运行
            coalesce=True,  # 合并错过的任务，避免堆积
            misfire_grace_time=300,  # 错过任务的宽限期(秒)，超过则跳过
            replace_existing=True,  # 替换已存在的同ID任务
        )
        if scheduler.state == 0:
            scheduler.start()
        elif scheduler.state == 2:
            scheduler.resume()
        scheduler_state_map = {0: "停止", 1: "运行", 2: "暂停"}
        logging.info(">>> 重载调度器")
        logging.info(f"调度状态: {scheduler_state_map[scheduler.state]}")
        logging.info(f"定时规则: {crontab}")
        logging.info(f"现有任务: {scheduler.get_jobs()}")
        return True
    else:
        logging.info(">>> no crontab")
        return False


def init():
    global config_data, task_plugins_config_default
    logging.info(">>> 初始化配置")
    # 检查配置文件是否存在
    if not os.path.exists(CONFIG_PATH):
        if not os.path.exists(os.path.dirname(CONFIG_PATH)):
            os.makedirs(os.path.dirname(CONFIG_PATH))
        with open("quark_config.json", "rb") as src, open(CONFIG_PATH, "wb") as dest:
            dest.write(src.read())

    # 读取配置
    config_data = Config.read_json(CONFIG_PATH)
    Config.breaking_change_update(config_data)
    if not isinstance(config_data.get("magic_regex"), dict):
        config_data["magic_regex"] = {}

    # 默认管理账号
    config_data["webui"] = {
        "username": os.environ.get("WEBUI_USERNAME")
        or config_data.get("webui", {}).get("username", "admin"),
        "password": os.environ.get("WEBUI_PASSWORD")
        or config_data.get("webui", {}).get("password", "admin123"),
    }

    # 默认定时规则
    if not config_data.get("crontab"):
        config_data["crontab"] = "0 8,18,20 * * *"

    # 初始化插件配置
    _, plugins_config_default, task_plugins_config_default = Config.load_plugins()
    for name, config in plugins_config_default.items():
        for key, value in config.items():
            config[key] = (
                config_data.setdefault("plugins", {})
                .setdefault(name, {})
                .get(key, value)
            )
    config_data["plugins"] = plugins_config_default

    # 更新配置
    Config.write_json(CONFIG_PATH, config_data)


if __name__ == "__main__":
    init()
    reload_tasks()
    logging.info(">>> 启动Web服务")
    logging.info(f"运行在: http://{HOST}:{PORT}")
    app.run(
        debug=DEBUG,
        host=HOST,
        port=PORT,
    )
