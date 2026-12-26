"""交易所公告休市日（data/reference/market-holidays.json）的唯一讀取入口。

「應有交易日」的判斷（update_state、fetch_data、database_audit）都用這裡，
避免休市日被當成漏抓。讀取失敗回空集合，呼叫端行為等同沒有休市表。
"""
import json
import os

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "data", "reference", "market-holidays.json")


def load(market, path=None):
    """回傳該市場（"tw"／"us"）的休市日集合（YYYY-MM-DD 字串）。"""
    try:
        with open(path or PATH, encoding="utf-8") as f:
            days = json.load(f)[market]["holidays"]
        return frozenset(str(d) for d in days)
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()
