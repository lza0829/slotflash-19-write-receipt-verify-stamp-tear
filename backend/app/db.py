from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import resolve_db_path


class TxBusy(Exception):
    """单写者事务拿锁失败（并发写入），调用方按冲突处理，不长等。"""


class CommitAndRaise(Exception):
    """标记异常：事务内已落的留痕（如拒单）应先提交，再把异常抛给上层转 HTTP 响应。"""

# 校验戳状态机（固件仓物化戳）
VERIFY_STATES = ("未校验", "校验中", "已校验", "校验失败")
SEALED = "已校验"
# 写闪单状态机
ORDER_STATES = ("写闪中", "已完成", "已回滚", "已拒单")
# 闪槽写态
SLOT_WRITE_STATES = ("空", "写闪中", "完好", "脏")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS firmwares (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  digest TEXT NOT NULL,
  verify_state TEXT NOT NULL,
  verify_progress INTEGER NOT NULL DEFAULT 0,      -- 摘要进度 0..100
  digest_matched INTEGER NOT NULL DEFAULT 0,      -- 摘要是否对得上 0/1
  size_kb INTEGER NOT NULL DEFAULT 0,
  ready_at TEXT
);
CREATE TABLE IF NOT EXISTS boards (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  active_slot TEXT NOT NULL,
  watchdog_sec INTEGER NOT NULL DEFAULT 30
);
CREATE TABLE IF NOT EXISTS slots (
  id INTEGER PRIMARY KEY,
  board_id INTEGER NOT NULL,
  slot_key TEXT NOT NULL,
  role TEXT NOT NULL,
  firmware_id INTEGER,
  write_state TEXT NOT NULL,
  boot_color TEXT NOT NULL DEFAULT '灰',
  prev_firmware_id INTEGER,                       -- 开写前槽上版本，回滚用
  prev_write_state TEXT,
  prev_role TEXT,
  FOREIGN KEY(board_id) REFERENCES boards(id),
  FOREIGN KEY(firmware_id) REFERENCES firmwares(id),
  UNIQUE(board_id, slot_key)
);
CREATE TABLE IF NOT EXISTS flash_orders (
  id INTEGER PRIMARY KEY,
  board_id INTEGER NOT NULL,
  target_slot TEXT NOT NULL,
  firmware_id INTEGER NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL,
  sealed_at TEXT,                                 -- 开写当时读到的物化戳快照
  slot_id INTEGER,
  reject_reason TEXT
);
CREATE TABLE IF NOT EXISTS boot_chain (
  id INTEGER PRIMARY KEY,
  board_id INTEGER NOT NULL UNIQUE,
  pending_slot TEXT,
  color TEXT NOT NULL,
  fail_streak INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT,
  FOREIGN KEY(board_id) REFERENCES boards(id)
);
CREATE TABLE IF NOT EXISTS rollback_policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL,
  hold_sec INTEGER NOT NULL DEFAULT 20
);
-- 附件/审计流水：只允许 INSERT，永不参与入槽资格判定，禁止反写 firmwares
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  ref TEXT,
  detail TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

# 触发器把「物化戳只能由校验推进正向盖、终态不可回退/不可被事件改写」钉在库层
_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS trg_firmware_verify_transition
BEFORE UPDATE OF verify_state ON firmwares
WHEN OLD.verify_state = '已校验'
BEGIN
  SELECT RAISE(ABORT, '物化校验戳为终态，禁止回退或被流水改写');
END;

CREATE TRIGGER IF NOT EXISTS trg_firmware_seal_integrity
BEFORE UPDATE OF verify_state ON firmwares
WHEN NEW.verify_state = '已校验'
  AND (NEW.verify_progress <> 100 OR NEW.digest_matched <> 1)
BEGIN
  SELECT RAISE(ABORT, '进度未达 100% 或摘要不符，禁止盖已校验戳');
END;

CREATE TRIGGER IF NOT EXISTS trg_firmware_insert_seal
BEFORE INSERT ON firmwares
WHEN NEW.verify_state = '已校验'
  AND (NEW.verify_progress <> 100 OR NEW.digest_matched <> 1)
BEGIN
  SELECT RAISE(ABORT, '新建包不得凭空带合法已校验戳');
END;

-- 事件表只追加：UPDATE/DELETE 直接拒绝，从结构上禁止「用流水偷改已刷戳」
CREATE TRIGGER IF NOT EXISTS trg_events_no_update
BEFORE UPDATE ON events
BEGIN
  SELECT RAISE(ABORT, '事件流水只作附件，禁止更新');
END;
CREATE TRIGGER IF NOT EXISTS trg_events_no_delete
BEFORE DELETE ON events
BEGIN
  SELECT RAISE(ABORT, '事件流水只作附件，禁止删除');
END;
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(resolve_db_path(), check_same_thread=False, timeout=2)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 每请求短连接场景使用默认 DELETE 日志：避免 WAL 在连接全关时检查点
    # 带来的跨连接陈旧快照；写串行化由 immediate_tx 的 BEGIN IMMEDIATE 保证
    conn.execute("PRAGMA journal_mode = DELETE")
    return conn


@contextmanager
def db():
    """自动提交/回滚的事务连接（延迟事务，供只读或短写使用）。"""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def immediate_tx():
    """
    单写者事务：BEGIN IMMEDIATE 立即拿写锁。
    校验推进与写闪成败必须在同一笔这种事务里，半截失败整体回滚，杜绝脏入槽资格。
    拿不到锁快速抛 TxBusy，由路由转成冲突响应。
    """
    conn = connect()
    committed = False
    try:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise TxBusy("另一笔写闪事务在途，请重试") from exc
        try:
            yield conn
        except CommitAndRaise:
            # 留痕已落，先提交再向上抛业务异常
            conn.commit()
            committed = True
            raise
        conn.commit()
        committed = True
    finally:
        if not committed:
            conn.rollback()
        conn.close()


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


def reset_database() -> None:
    """测试夹具用：删表重建为空 schema（路径由 SLOTFLASH_DB 决定）。"""
    conn = connect()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for t in (
            "events", "flash_orders", "slots", "boot_chain", "rollback_policy",
            "firmwares", "boards", "settings",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {t}")
        conn.commit()
        init_schema(conn)
        conn.commit()
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    # 旧库平滑加列（底座快照可能已存在）
    if not _has_column(conn, "firmwares", "verify_progress"):
        conn.execute("ALTER TABLE firmwares ADD COLUMN verify_progress INTEGER NOT NULL DEFAULT 0")
    if not _has_column(conn, "firmwares", "digest_matched"):
        conn.execute("ALTER TABLE firmwares ADD COLUMN digest_matched INTEGER NOT NULL DEFAULT 0")
    if not _has_column(conn, "slots", "prev_firmware_id"):
        conn.execute("ALTER TABLE slots ADD COLUMN prev_firmware_id INTEGER")
    if not _has_column(conn, "slots", "prev_write_state"):
        conn.execute("ALTER TABLE slots ADD COLUMN prev_write_state TEXT")
    if not _has_column(conn, "slots", "prev_role"):
        conn.execute("ALTER TABLE slots ADD COLUMN prev_role TEXT")
    if not _has_column(conn, "flash_orders", "sealed_at"):
        conn.execute("ALTER TABLE flash_orders ADD COLUMN sealed_at TEXT")
    if not _has_column(conn, "flash_orders", "slot_id"):
        conn.execute("ALTER TABLE flash_orders ADD COLUMN slot_id INTEGER")
    if not _has_column(conn, "flash_orders", "reject_reason"):
        conn.execute("ALTER TABLE flash_orders ADD COLUMN reject_reason TEXT")
    # 已有的「已校验」种子数据补成合法终态
    conn.execute(
        "UPDATE firmwares SET verify_progress=100, digest_matched=1 "
        "WHERE verify_state='已校验' AND (verify_progress<>100 OR digest_matched<>1)"
    )
    conn.executescript(_TRIGGERS)
