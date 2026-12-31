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

# 試算問卷與補助健檢各算得出哪幾項。問答請人改用工具時照這裡講，算不出來的才不會也叫人去填
QUESTIONNAIRE_SCOPE = "租金補貼"
SCAN_SCOPE = "、".join(scheme.name for scheme in ALL_SCHEMES)
