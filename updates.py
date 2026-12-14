# -*- coding: utf-8 -*-
"""可选更新检查。

Microsoft Store 版本由 Store 自动更新；独立 exe 版本可通过一个静态 JSON
更新源（例如 GitHub Pages / 公司服务器）检查新版本。

默认 UPDATE_FEED_URL 为空，不会发起任何网络请求。配置后，用户点击
「关于 → 检查更新」或启动时才会请求该 JSON；不会上传任何文件或个人信息。
"""

import ctypes
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Optional

# 例：https://your-name.github.io/invoice-print/latest.json
# 也可以在运行环境中用 INVOICE_PRINT_UPDATE_URL 覆盖，方便测试。
UPDATE_FEED_URL = ""

MAX_FEED_BYTES = 200 * 1024


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    url: str
    notes: str = ""
    sha256: str = ""
    mandatory: bool = False


def feed_url() -> str:
    return (os.environ.get("INVOICE_PRINT_UPDATE_URL") or UPDATE_FEED_URL).strip()


def is_msix_packaged() -> bool:
    """当前进程是否运行在 MSIX/Store 包内。"""
    if os.name != "nt":
        return False
    try:
        length = ctypes.c_ulong(0)
        result = ctypes.windll.kernel32.GetCurrentPackageFullName(
            ctypes.byref(length), None
        )
        # ERROR_INSUFFICIENT_BUFFER = 122：说明进程属于某个包
        return result == 122
    except Exception:
        return False


def parse_version(value) -> tuple:
    parts = []
    for piece in re.findall(r"\d+", str(value or ""))[:4]:
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def is_newer(latest_version: str, current_version: str) -> bool:
    return parse_version(latest_version) > parse_version(current_version)


def check_for_update(current_version: str,
                     timeout: float = 6.0) -> Optional[UpdateInfo]:
    """读取更新源 JSON；有新版本返回 UpdateInfo，否则返回 None。"""
    url = feed_url()
    if not url:
        raise UpdateError("未配置更新源")
    if not url.startswith(("https://", "http://")):
        raise UpdateError("更新源地址必须使用 http/https")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "InvoiceMergePrint-Updater/1.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(MAX_FEED_BYTES + 1)
    except Exception as exc:
        raise UpdateError("无法连接更新服务器：%s" % exc)
    if len(payload) > MAX_FEED_BYTES:
        raise UpdateError("更新信息过大")
    try:
        data = json.loads(payload.decode("utf-8"))
    except Exception as exc:
        raise UpdateError("更新信息不是有效 JSON：%s" % exc)
    if not isinstance(data, dict):
        raise UpdateError("更新信息格式不正确")
    version = str(data.get("version", "")).strip()
    download = str(data.get("url", "")).strip()
    if not version or not download:
        raise UpdateError("更新信息缺少 version/url")
    if not download.startswith(("https://", "http://")):
        raise UpdateError("下载地址必须使用 http/https")
    info = UpdateInfo(
        version=version,
        url=download,
        notes=str(data.get("notes", "") or "").strip(),
        sha256=str(data.get("sha256", "") or "").strip().lower(),
        mandatory=bool(data.get("mandatory", False)),
    )
    return info if is_newer(info.version, current_version) else None


def open_url(url: str) -> None:
    os.startfile(url)


def open_store_updates() -> None:
    os.startfile("ms-windows-store://downloadsandupdates")
