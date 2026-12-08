"""构建「助攻榜」数据（data/assist.json）。

实际逻辑在插件根目录的 ``assist_builder.py`` 中，插件后台任务也会复用它；
本脚本只是命令行入口：

    python scripts/build_assist.py
    python scripts/build_assist.py --dry-run
"""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))

import assist_builder  # noqa: E402

if __name__ == "__main__":
    sys.exit(assist_builder.main())
