"""Pytest 配置和共享 fixtures."""
import sys
from pathlib import Path
# 添加 src 目录到 Python 路径
PROJECT_ROOT = Path(__file__).parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
