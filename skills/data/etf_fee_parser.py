#!/usr/bin/env python3
"""交易所 ETF 商品規格頁「管理費／保管費」文字 → 費率級距。

只做文字轉換，不連網、不補值。任何一項不合理（級距不連續、中文與數字不一致、找不到費率）
都丟出 ValueError，由呼叫端列入人工核對，不得猜測。
"""
import re

_FULL = str.maketrans("０１２３４５６７８９．％：；，（）～－＜＝　", "0123456789.%:;,()~-<= ")
_CN = {c: i for i, c in enumerate("零壹貳參肆伍陸柒捌玖")}
_CN_FEE = re.compile(r"百分之([零壹貳參肆伍陸柒捌玖]+)(?:點([零壹貳參肆伍陸柒捌玖]+))?\s*\(\s*([\d.]+)\s*%\s*\)")
_CN_AMOUNT = re.compile(r"([壹貳參肆伍陸柒捌玖])([拾佰仟])億")
_RATE = re.compile(r"(\d+(?:\.\d+)?)\s*%|(?<=[:)])\s*(0\.\d+)(?=\s|$)")
_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(億|兆|(?=[-~至?]))")


def normalize(raw):
    text = re.sub(r"<[^>]+>", " ", str(raw or "")).translate(_FULL)

    def chinese_rate(m):
        cn = float("".join(str(_CN[c]) for c in m.group(1)) + "."
                   + "".join(str(_CN[c]) for c in (m.group(2) or "零")))
        if abs(cn - float(m.group(3))) > 1e-9:
            raise ValueError(f"官方文字中文費率 {cn}% 與數字 {m.group(3)}% 不一致")
        return m.group(3) + "%"

    text = _CN_FEE.sub(chinese_rate, text)
    text = _CN_AMOUNT.sub(lambda m: str(_CN[m.group(1)] * {"拾": 10, "佰": 100, "仟": 1000}[m.group(2)]) + "億", text)
    return re.sub(r"\s+", " ", text).strip()


def _amounts(segment):
    found = []
    for num, unit in _AMOUNT.findall(segment):
        value = float(num.replace(",", "")) * (10000 if unit == "兆" else 1)
        if value not in found:
            found.append(value)
    return found


def _num(v):
    return int(v) if v is not None and float(v).is_integer() else v


def parse_fee(raw):
    """回傳 (method, tiers)。method：fixed／marginal_cumulative／aum_threshold／tier_basis_unstated。"""
    text = normalize(raw)
    segments, start = [], 0
    for m in _RATE.finditer(text):
        segments.append((_amounts(text[start:m.start()]), float(m.group(1) or m.group(2))))
        start = m.end()
    if not segments:
        raise ValueError(f"找不到費率：{text[:80]}")
    if any(not 0 < rate <= 3 for _, rate in segments):
        raise ValueError(f"費率超出合理範圍：{text[:80]}")
    if len(segments) == 1:
        if segments[0][0]:
            raise ValueError(f"只有一段卻有規模條件：{text[:80]}")
        return "fixed", [{"min_aum_100m": 0, "max_aum_100m": None, "rate_pct": segments[0][1]}]
    tiers, lower = [], 0
    for i, (amounts, rate) in enumerate(segments):
        last = i == len(segments) - 1
        if i == 0:
            ok, upper = len(amounts) == 1, amounts[-1] if amounts else None
        elif last:
            ok, upper = amounts == [lower], None
        elif len(amounts) == 1:
            # 「50 億以上 0.06%；300 億以上 0.055%」：上限就是下一段的起點
            following = segments[i + 1][0]
            ok, upper = amounts == [lower] and len(following) == 1, following[0] if following else None
        else:
            ok, upper = len(amounts) == 2 and amounts[0] == lower, amounts[-1] if amounts else None
        if not ok or (upper is not None and upper <= lower):
            raise ValueError(f"級距不連續（第 {i + 1} 段 {amounts}）：{text[:160]}")
        tiers.append({"min_aum_100m": _num(lower), "max_aum_100m": _num(upper), "rate_pct": rate})
        lower = upper
    # 「逐日累計」是每日計提，不代表分段累進；只有寫明「之部分」等字樣才算
    if re.search(r"部[分份]|總和|除收取上述", text):
        method = "marginal_cumulative"
    elif re.search(r"以[下上](\([含]\))?時|元時|億時|\)時", text):
        method = "aum_threshold"
    else:
        method = "tier_basis_unstated"
    return method, tiers
