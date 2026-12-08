"""pytest 全局设置：隔离 AstrBot 的运行时数据目录。

AstrBot 的 ``get_astrbot_root()`` 默认取当前工作目录，如果直接在本插件目录下
导入 ``astrbot``，会在插件目录里生成 ``data/cmd_config.json`` 等运行时文件。
这里在导入任何 astrbot 模块之前把 ``ASTRBOT_ROOT`` 指向临时目录。
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile

_TEMP_ROOT = tempfile.mkdtemp(prefix="astrbot-vcpedia-test-")
os.environ.setdefault("ASTRBOT_ROOT", _TEMP_ROOT)
atexit.register(lambda: shutil.rmtree(_TEMP_ROOT, ignore_errors=True))
