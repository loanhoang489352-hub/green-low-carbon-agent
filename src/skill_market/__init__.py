"""
技能市场(Skill Market)

把"低碳出行"这类业务能力做成**可安装、可分发、可卸载**的技能包,
让智能体拥有自己的技能市场 —— 装上即用,不用就卸,不留痕。

模块划分:
  manifest.py  清单契约(机器可读的能力描述)
  safety.py    静态安全扫描(未声明权限的危险调用 → 拒绝安装)
  catalog.py   目录聚合(builtin / local / installed / remote)
  installer.py 安装/卸载/更新(解压防 zip-slip,原子落盘)
  loader.py    热加载(装完立刻生效,可回滚)
  doctor.py    自检(清单/入口/依赖/校验和/权限)
  store.py     持久化(SQLite)
"""

from .catalog import SkillCatalog
from .doctor import doctor_all, doctor_check
from .installer import InstallError, SkillInstaller
from .loader import SkillPackageLoader, get_package_loader
from .manifest import ManifestError, SkillManifest
from .safety import scan_package, scan_source

__all__ = [
    "SkillCatalog",
    "SkillInstaller",
    "InstallError",
    "SkillPackageLoader",
    "get_package_loader",
    "SkillManifest",
    "ManifestError",
    "scan_package",
    "scan_source",
    "doctor_all",
    "doctor_check",
]
