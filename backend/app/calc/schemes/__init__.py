"""方案註冊表：/api/scan 逐一評估這裡列出的方案。"""

from __future__ import annotations

from app.calc.schemes.base import Scheme
from app.calc.schemes.ltc import LtcScheme
from app.calc.schemes.pioneer import PioneerScheme, TrainingRewardScheme
from app.calc.schemes.rent import RentScheme
from app.calc.schemes.unemployment import UnemploymentScheme

ALL_SCHEMES: list[Scheme] = [
    RentScheme(),
    PioneerScheme(),
    TrainingRewardScheme(),
    UnemploymentScheme(),
    LtcScheme(),
]

# 補助健檢算得出來的項目。問答請人改用健檢時照這份清單講，算不出來的才不會也叫人去填
SCAN_SCOPE = "、".join(scheme.name for scheme in ALL_SCHEMES)
