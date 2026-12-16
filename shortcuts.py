# -*- coding: utf-8 -*-
"""为商店版创建稳定的桌面快捷方式。

影响范围：仅 Windows 的用户桌面快捷方式和图标缓存；不修改已安装的包文件、
用户发票、独立版配置或其他快捷方式。调用方负责仅在商店版首次成功启动后启用。
"""

import ctypes
import os
import shutil
from pathlib import Path

SHORTCUT_FILENAME = "PDF 发票合并打印助手.lnk"
EXECUTION_ALIAS = "InvoiceMergePrint.exe"
ICON_FILENAME = "InvoiceMergePrint.ico"
DESCRIPTION = "PDF 发票合并打印助手"
_CSIDL_DESKTOPDIRECTORY = 0x0010


def _local_app_data():
    value = os.environ.get("LOCALAPPDATA")
    if value:
        return Path(value)
    return Path.home() / "AppData" / "Local"


def default_desktop_dir():
    """返回当前用户真实桌面，兼容 OneDrive 等重定向位置。"""
    if os.name != "nt":
        raise OSError("Desktop shortcuts require Windows")
    buffer = ctypes.create_unicode_buffer(32768)
    result = ctypes.windll.shell32.SHGetFolderPathW(
        None, _CSIDL_DESKTOPDIRECTORY, None, 0, buffer
    )
    if result != 0 or not buffer.value:
        raise OSError("Cannot locate the current user's Desktop folder")
    return Path(buffer.value)


def default_target_path():
    """清单声明的 AppExecutionAlias 位于用户稳定的 WindowsApps 目录。"""
    return _local_app_data() / "Microsoft" / "WindowsApps" / EXECUTION_ALIAS


def _cache_icon(source, cache_dir):
    """把图标复制到不随商店版本号变化的用户目录。"""
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError("Application icon is missing: %s" % source)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / ICON_FILENAME
    try:
        if target.is_file() and target.read_bytes() == source.read_bytes():
            return target
    except OSError:
        pass
    temporary = cache_dir / (ICON_FILENAME + ".tmp")
    shutil.copyfile(str(source), str(temporary))
    os.replace(str(temporary), str(target))
    return target


def _save_link(link_path, target, icon):
    """COM objects are local to this call and released before CoUninitialize."""
    import win32com.client

    shell = win32com.client.Dispatch("WScript.Shell")
    link = shell.CreateShortcut(str(link_path))
    link.TargetPath = str(target)
    link.WorkingDirectory = str(target.parent)
    link.Description = DESCRIPTION
    if icon is not None:
        link.IconLocation = "%s,0" % icon
    link.Save()


def create_desktop_shortcut(desktop_dir=None, target_path=None, icon_source=None,
                            icon_cache_dir=None):
    """创建或修复快捷方式，返回 .lnk 路径。

    目标指向安装时生成、升级后保持不变的执行别名，而不是带版本号的
    WindowsApps 安装目录。图标单独缓存，链接失效时可按同样方法无感修复。
    """
    desktop = Path(desktop_dir) if desktop_dir is not None else default_desktop_dir()
    if not desktop.is_dir():
        raise FileNotFoundError("Desktop folder is unavailable: %s" % desktop)
    target = Path(target_path) if target_path is not None else default_target_path()
    target = Path(os.path.abspath(str(target)))
    if not target.is_file():
        raise FileNotFoundError("Packaged app alias is unavailable: %s" % target)

    icon = None
    if icon_source is not None:
        cache = (Path(icon_cache_dir) if icon_cache_dir is not None
                 else _local_app_data() / "InvoicePrintAssistant")
        icon = _cache_icon(icon_source, cache)

    link_path = desktop / SHORTCUT_FILENAME
    import pythoncom

    pythoncom.CoInitialize()
    try:
        _save_link(link_path, target, icon)
    finally:
        pythoncom.CoUninitialize()
    if not link_path.is_file():
        raise OSError("Shortcut was not created: %s" % link_path)
    return link_path