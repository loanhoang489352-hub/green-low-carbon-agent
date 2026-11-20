"""
项目路径统一管理
所有模块应从这里导入路径,避免散落的 Path(__file__).parent.parent.parent
"""

from pathlib import Path
import os

# src/paths.py → 项目根
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
SRC_DIR: Path = Path(__file__).resolve().parent

_data_dir_setting = os.environ.get("DATA_DIR", "data").strip() or "data"
_data_dir_path = Path(_data_dir_setting).expanduser()
DATA_DIR: Path = (
    _data_dir_path if _data_dir_path.is_absolute() else PROJECT_ROOT / _data_dir_path
).resolve()
_knowledge_dir = Path(os.environ.get("KNOWLEDGE_BASE_DIR", str(PROJECT_ROOT / "knowledge_base"))).expanduser()
KNOWLEDGE_BASE_DIR: Path = (_knowledge_dir if _knowledge_dir.is_absolute() else PROJECT_ROOT / _knowledge_dir).resolve()
CONFIG_DIR: Path = PROJECT_ROOT / "config"
WEB_DIR: Path = PROJECT_ROOT / "web"
LOG_DIR: Path = DATA_DIR / "logs"
VECTOR_DB_DIR: Path = DATA_DIR / "vector_db"

# 常用数据库路径
ACCOUNTS_DB: Path = DATA_DIR / "accounts.db"
USER_PROFILES_DB: Path = DATA_DIR / "user_profiles.db"
FEEDBACK_DB: Path = DATA_DIR / "feedback.db"
POLICY_UPDATES_DB: Path = DATA_DIR / "policy_updates.db"
SHORT_TERM_DB: Path = DATA_DIR / "short_term.db"  # P5-G: STM 持久化
LONG_TERM_MEMORY_DB: Path = DATA_DIR / "long_term_memory.db"
BEHAVIOR_TRACKER_DB: Path = DATA_DIR / "behavior_tracker.db"
ENERGY_ACTIONS_DB: Path = DATA_DIR / "energy_actions.db"  # P12.1: 节能行动 & streak
HOUSEHOLDS_DB: Path = DATA_DIR / "households.db"  # P12.2: 家庭画像 + 节能方案
REPORTS_DIR: Path = DATA_DIR / "reports"  # P14: HTML 报告目录
SKILL_MARKET_DB: Path = DATA_DIR / "skill_market.db"  # 技能市场:安装记录
SKILL_MARKET_DIR: Path = DATA_DIR / "skill_market"  # 技能市场:已安装技能包
SKILL_MARKET_TMP: Path = SKILL_MARKET_DIR / "tmp"  # 技能市场:安装临时目录
SKILL_MARKET_CACHE: Path = SKILL_MARKET_DIR / "cache"  # 技能市场:远程目录缓存


def ensure_data_dirs() -> None:
    """确保所有数据目录存在"""
    for d in (DATA_DIR, VECTOR_DB_DIR, LOG_DIR, KNOWLEDGE_BASE_DIR,
              SKILL_MARKET_DIR, SKILL_MARKET_TMP, SKILL_MARKET_CACHE):
        d.mkdir(parents=True, exist_ok=True)
