"""方案註冊表：/api/scan 逐一評估這裡列出的方案。"""

from __future__ import annotations

from app.calc.schemes.base import Scheme
from app.calc.schemes.rent import RentScheme

ALL_SCHEMES: list[Scheme] = [
    RentScheme(),
]
