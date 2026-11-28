import os
import sys
import tempfile

# 必须在导入 app.* 之前固定测试库路径：路由在 app.main 导入时即绑定
BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

_TEST_DIR = tempfile.mkdtemp(prefix="slotflash-pytest-")
os.environ["SLOTFLASH_DB"] = os.path.join(_TEST_DIR, "test.db")
