# plugins: 调用 alist 实现跨网盘转存
# author: https://github.com/jenfonro

import os
import re
import json
import requests

try:
    from media_filters import send_nas_hub_webhook
except ImportError:
    send_nas_hub_webhook = None

_TV_VIDEO_EXT = r"mp4|mkv|avi|mov|wmv|flv|webm|m4v|ts|m2ts"
_TV_SUB_EXT = r"srt|ass|ssa|sub|idx|vtt|sup"
_SXXEXX_RE = re.compile(r"(?i)s0*(\d{1,3})e0*(\d{1,4})(?!\d)")
_SEASON_DIR_RE = re.compile(r"(?i)^(?:season|s)\s*0*(\d+)$")
_SPECIAL_DIR_RE = re.compile(r"(?i)^(?:specials?|sp|extras?|ova|oad)$")


def _natural_sort_key(text):
    parts = re.split(r"(\d+)", str(text or ""))
    return [
        (0, int(part)) if part.isdigit() else (1, part.lower())
        for part in parts
        if part != ""
    ]


def _subdir_sort_key(item):
    name = item.get("name", "") if isinstance(item, dict) else str(item or "")
    stripped = name.strip()
    season_match = _SEASON_DIR_RE.match(stripped)
    if season_match:
        season_num = int(season_match.group(1))
        if season_num > 0:
            return (0, season_num, _natural_sort_key(name))
        return (2, 0, _natural_sort_key(name))
    if _SPECIAL_DIR_RE.match(stripped):
        return (2, 1, _natural_sort_key(name))
    return (1, 0, _natural_sort_key(name))


def _file_sort_key(name):
    text = str(name or "")
    is_sub = 1 if re.search(rf"\.({_TV_SUB_EXT})$", text, re.IGNORECASE) else 0
    match = _SXXEXX_RE.search(text)
    if match:
        season = int(match.group(1))
        episode = int(match.group(2))
        bucket = 0 if season > 0 else 1
        return (bucket, season, episode, is_sub, _natural_sort_key(text))
    return (2, 0, 0, is_sub, _natural_sort_key(text))


class Alist_sync:

    default_config = {
        "url": "",  # Alist服务器URL
        "token": "",  # Alist服务器Token
        "quark_storage_id": "",  # Alist 服务器夸克存储 ID
        "save_storage_id": "",  # Alist 服务器同步的存储 ID
        "tv_mode": "",  # TV库模式，填入非0值开启
        # TV库模式说明：
        # 1.开启后，会验证文件名是否包含S01E01的正则（支持常见视频及配套字幕格式），
        # 2.会对比保存目录下是否存在该剧集的视频文件，如果不存在才会进行同步
        # 3.夸克目录及同步目录均会提取S01E01进行匹配，不受其它字符影响
    }
    is_active = False
    # 缓存参数

    default_task_config = {
        "enable": False,  # 当前任务开关，
        "save_path": "",  # 需要同步目录，默认空时路径则会与夸克的保存路径一致，不开启完整路径模式时，默认根目录为保存驱动的根目录
        "verify_path": "",  # 验证目录，主要用于影视库避免重复文件，一般配合alist的别名功能及full_path_mode使用，用于多个网盘的源合并成一个目录
        "full_path_mode": False,  # 完整路径模式
        # 完整路径模式开启后不再限制保存目录的存储驱动，将根据填入的路径进行保存，需要填写完整的alist目录
    }

    def __init__(self, **kwargs):
        if kwargs:
            for key, _ in self.default_config.items():
                if key in kwargs:
                    val = kwargs[key]
                    if key == "url" and isinstance(val, str):
                        val = val.rstrip("/")
                    setattr(self, key, val)
                else:
                    print(f"{self.__class__.__name__} 模块缺少必要参数: {key}")
            if self.url and self.token:
                if self.verify_server():
                    self.is_active = True

    def _base_url(self):
        return str(getattr(self, "url", "") or "").rstrip("/")

    def _send_request(self, method, url, **kwargs):
        headers = {"Authorization": self.token, "Content-Type": "application/json"}
        if "headers" in kwargs:
            headers = kwargs["headers"]
            del kwargs["headers"]
        kwargs.setdefault("timeout", 30)
        try:
            response = requests.request(method, url, headers=headers, **kwargs)
            return response
        except Exception as e:
            print(f"_send_request error:\n{e}")
            fake_response = requests.Response()
            fake_response.status_code = 500
            fake_response._content = b'{"status": 500, "message": "request error"}'
            return fake_response

    def verify_server(self):
        url = f"{self._base_url()}/api/me"
        querystring = ""
        headers = {"Authorization": self.token, "Content-Type": "application/json"}
        try:
            response = requests.request(
                "GET", url, headers=headers, params=querystring, timeout=30
            )
            response.raise_for_status()
            response = response.json()
            if not isinstance(response, dict):
                print("Alist同步: 服务器响应格式错误")
                return False
            if response.get("code") == 200:
                data = response.get("data")
                if not isinstance(data, dict) or not data.get("username"):
                    print("Alist同步: 用户信息格式错误")
                    return False
                if data.get("username") == "guest":
                    print(f"Alist登陆失败，请检查token")
                else:
                    print(
                        f"Alist登陆成功，当前用户: {data.get('username')}"
                    )
                    return True
            else:
                print(f"Alist同步: 连接服务器失败❌ {response.get('message')}")
        except (requests.exceptions.RequestException, ValueError) as e:
            print(f"获取Alist信息出错: {e}")
        return False

    def _mkdir(self, path):
        url = f"{self._base_url()}/api/fs/mkdir"
        payload = json.dumps({"path": path})
        response = self._send_request("POST", url, data=payload)
        if response.status_code != 200:
            print(f"Alist同步: 创建目录失败 {path}, HTTP {response.status_code}")
            return False
        try:
            body = response.json()
        except (ValueError, TypeError):
            print(f"Alist同步: 创建目录响应无效 {path}")
            return False
        if isinstance(body, dict) and body.get("code") == 200:
            return True
        msg = body.get("message", "") if isinstance(body, dict) else ""
        if "exist" in str(msg).lower():
            return True
        print(f"Alist同步: 创建目录失败 {path}, {msg}")
        return False

    def _copy_batch(self, names, src_dir, dst_dir):
        if src_dir == self.source_path and dst_dir == self.save_path:
            self.save_start(names)
            return
        orig_src, orig_dst = self.source_path, self.save_path
        try:
            self.source_path = src_dir
            self.save_path = dst_dir
            self.save_start(names)
        finally:
            self.source_path = orig_src
            self.save_path = orig_dst

    def _sync_subdir(self, source_dir, save_dir, verify_dir, rel_prefix="", depth=1, max_depth=5):
        if depth > max_depth:
            print(f"Alist同步: 子目录递归深度超过上限({max_depth})，跳过 {source_dir}")
            return
        sub_source = self.get_path_list(source_dir)
        if not sub_source:
            return

        sub_files = [item for item in sub_source if not item.get("is_dir")]
        sub_dirs = sorted(
            [item for item in sub_source if item.get("is_dir")],
            key=_subdir_sort_key,
        )

        if sub_files:
            verify_exists = self.get_path(verify_dir)
            if verify_exists is None:
                print(f"Alist同步: 获取子目录状态失败，跳过 {verify_dir}")
                return
            if verify_exists is False:
                sub_verify_list = []
            else:
                sub_verify_list = self.get_path_list(verify_dir)
                if sub_verify_list is None:
                    print(f"Alist同步: 获取校验子目录失败，跳过 {verify_dir}")
                    return

            self.get_save_file(sub_verify_list, sub_files)
            if self.save_file_data:
                if save_dir == verify_dir:
                    need_mkdir = verify_exists is False
                else:
                    dest_exists = self.get_path(save_dir)
                    if dest_exists is None:
                        print(f"Alist同步: 获取目标子目录失败，跳过 {save_dir}")
                        return
                    need_mkdir = dest_exists is False
                if need_mkdir:
                    self._mkdir(save_dir)
                self._copy_batch(self.save_file_data, source_dir, save_dir)
                for fname in self.save_file_data:
                    rel_name = f"{rel_prefix}/{fname}" if rel_prefix else fname
                    self.synced_files.append(rel_name)
                    print(f"└── 🎞️{rel_name}")

        for sub_dir in sub_dirs:
            name = sub_dir["name"]
            child_rel = f"{rel_prefix}/{name}" if rel_prefix else name
            self._sync_subdir(
                f"{source_dir.rstrip('/')}/{name}",
                f"{save_dir.rstrip('/')}/{name}",
                f"{verify_dir.rstrip('/')}/{name}",
                rel_prefix=child_rel,
                depth=depth + 1,
                max_depth=max_depth,
            )

    def run(self, task, **kwargs):
        if not task["addition"]["alist_sync"]["enable"]:
            return 0
        print(f"开始进行alist同步")
        self.synced_files = []

        # 获取夸克挂载根目录
        data = self.get_storage_path(self.quark_storage_id)
        if (
            not isinstance(data, dict)
            or not data.get("mount_path")
            or not isinstance(data.get("addition"), str)
            or "driver" not in data
        ):
            print("Alist同步: 获取夸克存储失败，跳过本次同步")
            return 0
        if data["driver"] != "Quark":
            print(
                f"Alist同步: 存储{self.quark_storage_id}非夸克存储❌ {data['driver']}"
            )
            return 0
        try:
            addition_data = json.loads(data["addition"])
            quark_mount_root_path = str(addition_data.get("root_folder_id", ""))
        except (ValueError, TypeError, AttributeError):
            quark_mount_root_path = re.sub(r".*root_folder_id\":\"", "", data["addition"])
            quark_mount_root_path = re.sub(r"\".*", "", quark_mount_root_path)
        if quark_mount_root_path != "0" and quark_mount_root_path != "":
            print(f"Alist同步: 存储{self.quark_storage_id}挂载的目录非夸克根目录❌")
            return 0
        self.quark_mount_path = data["mount_path"]

        # 获取保存路径的挂载根目录
        if self.save_storage_id != 0:
            data = self.get_storage_path(self.save_storage_id)
            if not isinstance(data, dict) or not data.get("mount_path"):
                print("Alist同步: 获取目标存储失败，跳过本次同步")
                return 0
            self.save_mount_path = data["mount_path"]

        # 保存的目录初始化
        if task["addition"]["alist_sync"]["save_path"] == "":
            self.save_path = (
                f"{self.save_mount_path.rstrip('/')}/{task['savepath'].lstrip('/')}"
            )
        else:
            self.save_path = task["addition"]["alist_sync"]["save_path"]
            if not task["addition"]["alist_sync"]["full_path_mode"]:
                if self.save_path.startswith("/"):
                    self.save_path = self.save_path[1:]
                if self.save_path.endswith("/"):
                    self.save_path = self.save_path[:-1]
                self.save_path = f"{self.save_mount_path}/{self.save_path}"
            else:
                if not self.save_path.startswith("/"):
                    self.save_path = "/" + self.save_path
                if self.save_path.endswith("/"):
                    self.save_path = self.save_path[:-1]

        # 获取保存目录是否存在
        destination_exists = self.get_path(self.save_path)
        if destination_exists is None:
            print("Alist同步: 获取目标目录失败，跳过本次同步")
            return 0
        if not destination_exists:
            dir_exists = False
        else:
            dir_exists = True

        # 初始化验证目录
        if task["addition"]["alist_sync"]["verify_path"]:
            self.verify_path = task["addition"]["alist_sync"]["verify_path"]
            if not task["addition"]["alist_sync"]["full_path_mode"]:
                self.verify_path = (
                    f"{self.save_mount_path.rstrip('/')}/{self.verify_path.strip('/')}"
                )
            else:
                self.verify_path = "/" + self.verify_path.strip("/")
        else:
            self.verify_path = self.save_path

        # 初始化夸克目录
        self.source_path = (
            f"{self.quark_mount_path.rstrip('/')}/{task['savepath'].lstrip('/')}"
        )
        # 初始化任务名
        self.taskname = f"{task['taskname']}"

        # 获取网盘已有文件
        source_dir_list = self.get_path_list(self.source_path)
        if not source_dir_list:
            print("获取夸克文件列表失败，请检查网络或手动刷新alist中的夸克目录")
            return 0
        if self.tv_mode == 0 or self.tv_mode == "":
            self.tv_mode = False
        else:
            self.tv_mode = True

        source_files = [item for item in source_dir_list if not item.get("is_dir")]
        source_subdirs = sorted(
            [item for item in source_dir_list if item.get("is_dir")],
            key=_subdir_sort_key,
        )

        # 如果是新建的目录则将所有顶层文件直接复制
        if not dir_exists and self.verify_path == self.save_path:
            self.get_save_file([], source_files)
        else:
            verify_dir_list = self.get_path_list(self.verify_path)
            if verify_dir_list is None:
                print("Alist同步: 获取校验目录失败，跳过本次同步")
                return 0
            self.get_save_file(verify_dir_list, source_files)

        if self.save_file_data:
            self.save_start(self.save_file_data)
            self.synced_files.extend(self.save_file_data)
            print("同步的文件列表：")
            for save_file in self.save_file_data:
                print(f"└── 🎞️{save_file}")

        # 递归同步子目录（如 Season 01 / Season 02）
        if source_subdirs:
            if not dir_exists:
                self._mkdir(self.save_path)
            for subdir in source_subdirs:
                name = subdir["name"]
                self._sync_subdir(
                    f"{self.source_path.rstrip('/')}/{name}",
                    f"{self.save_path.rstrip('/')}/{name}",
                    f"{self.verify_path.rstrip('/')}/{name}",
                    rel_prefix=name,
                    depth=1,
                    max_depth=5,
                )

        if self.synced_files:
            if send_nas_hub_webhook is not None:
                send_nas_hub_webhook(
                    "media.synced",
                    f"《{self.taskname}》已同步 {len(self.synced_files)} 个文件到本地",
                    "\n".join(self.synced_files),
                    level="info",
                    extra={
                        "taskname": self.taskname,
                        "save_path": self.save_path,
                        "count": len(self.synced_files),
                        "files": list(self.synced_files),
                    },
                )
        else:
            print("没有需要同步的文件")

    def save_start(self, save_file_data):
        url = f"{self._base_url()}/api/fs/copy"
        payload = json.dumps(
            {
                "src_dir": self.source_path,
                "dst_dir": self.save_path,
                "names": save_file_data,
            }
        )
        response = self._send_request("POST", url, data=payload)
        if response.status_code != 200:
            print("未能进行Alist同步，请手动同步")
        else:
            print("Alist创建任务成功")
        self.copy_task = response.json()

    def _tv_episode_key(self, name):
        match = re.search(r"(?i)(s\d{1,3}e\d{1,4})(?!\d)", name or "")
        return match.group(1).lower() if match else None

    def get_save_file(self, target_dir_list, source_dir_list):
        self.save_file_data = []
        escaped_task = re.escape(self.taskname)
        tv_video_re = re.compile(
            rf"{escaped_task}\.s\d{{1,3}}e\d{{1,4}}\.({_TV_VIDEO_EXT})$",
            re.IGNORECASE,
        )
        tv_sub_re = re.compile(
            rf"{escaped_task}\.s\d{{1,3}}e\d{{1,4}}(?:\.[^./]+)?\.({_TV_SUB_EXT})$",
            re.IGNORECASE,
        )

        target_names = {
            item["name"] for item in target_dir_list if not item.get("is_dir")
        }
        target_tv_keys = set()
        if self.tv_mode:
            for item in target_dir_list:
                if item.get("is_dir"):
                    continue
                if re.search(rf"\.({_TV_VIDEO_EXT})$", item["name"], re.IGNORECASE):
                    key = self._tv_episode_key(item["name"])
                    if key:
                        target_tv_keys.add(key)

        source_mkv_keys = set()
        if self.tv_mode:
            for item in source_dir_list:
                if item.get("is_dir"):
                    continue
                if tv_video_re.search(item["name"]) and item["name"].lower().endswith(".mkv"):
                    key = self._tv_episode_key(item["name"])
                    if key:
                        source_mkv_keys.add(key)

        queued_tv_keys = set()
        for source_list in source_dir_list:
            if source_list.get("is_dir"):
                continue
            name = source_list["name"]
            if self.tv_mode:
                if tv_video_re.search(name):
                    ep_key = self._tv_episode_key(name)
                    if ep_key and ep_key in target_tv_keys:
                        continue
                    if ep_key and ep_key in source_mkv_keys and not name.lower().endswith(".mkv"):
                        print(f"{name}拥有相同版本的MKV文件，跳过复制")
                        continue
                    if ep_key and ep_key in queued_tv_keys:
                        continue
                    if ep_key:
                        queued_tv_keys.add(ep_key)
                    self.save_file_data.append(name)
                elif tv_sub_re.search(name):
                    if name not in target_names:
                        self.save_file_data.append(name)
            else:
                if name not in target_names:
                    self.save_file_data.append(name)

        self.save_file_data.sort(key=_file_sort_key)

    def get_path_list(self, path):
        payload = {
            "path": path, "password": "", "page": 1, "per_page": 0, "refresh": True
        }
        return self._list_directory(path, payload)

    def _list_directory(self, path, payload, allow_missing=False):
        url = f"{self._base_url()}/api/fs/list"
        response = self._send_request("POST", url, data=json.dumps(payload))
        if response.status_code != 200:
            print(f"获取Alist目录出错: {path}, HTTP {response.status_code}")
            return None
        try:
            body = response.json()
        except (ValueError, TypeError):
            print(f"获取Alist目录出错: {path}, 响应不是有效JSON")
            return None
        if not isinstance(body, dict):
            print(f"获取Alist目录出错: {path}, 响应格式错误")
            return None
        if body.get("code") != 200:
            message = str(body.get("message", "unknown error"))
            if (
                allow_missing
                and body.get("code") in (404, 500)
                and "object not found" in message.lower()
            ):
                return False
            print(f"获取Alist目录出错: {path}, code={body.get('code')}, {message}")
            return None
        data = body.get("data")
        if not isinstance(data, dict) or "content" not in data:
            print(f"获取Alist目录出错: {path}, 缺少目录数据")
            return None
        content = data["content"]
        if content is None:
            content = []
        if not isinstance(content, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not isinstance(item.get("is_dir"), bool)
            for item in content
        ):
            print(f"获取Alist目录出错: {path}, 文件列表格式错误")
            return None
        return content

    def get_path(self, path):
        payload = {"path": path, "password": "", "force_root": False}
        listing = self._list_directory(path, payload, allow_missing=True)
        if listing is None or listing is False:
            return listing
        return True

    def get_storage_path(self, storage_id):
        url = f"{self._base_url()}/api/admin/storage/get"
        headers = {"Authorization": self.token}
        querystring = {"id": storage_id}
        try:
            response = requests.request(
                "GET", url, headers=headers, params=querystring, timeout=30
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                print(f"Alist同步: 存储{storage_id}响应格式错误")
                return None
            if data.get("code") == 200:
                storage = data.get("data")
                if isinstance(storage, dict):
                    return storage
                print(f"Alist同步: 存储{storage_id}缺少存储数据")
            else:
                print(f"Alist同步: 存储{storage_id}连接失败❌ {data.get('message')}")
        except Exception as e:
            print(f"Alist同步: 获取Alist存储出错 {e}")
        return None
