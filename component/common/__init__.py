"""识别、优化和应用共用的素材、证据与归档。"""

import os
from pathlib import Path
import sys


REPOSITORY = Path(__file__).resolve().parents[2]

# 源码模式仍使用各模块原有的仓库路径。冻结版的资源目录只读。
USER_DATA = None
if sys.platform == "win32" and getattr(sys, "frozen", False):
    local = os.environ.get("LOCALAPPDATA")
    if not local or not Path(local).is_absolute():
        raise RuntimeError("无法定位 Windows 用户数据目录 LOCALAPPDATA")
    USER_DATA = Path(local) / "LaoZu-Toolkit"
