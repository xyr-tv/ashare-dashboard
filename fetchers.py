#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数据抓取层（免费源：新浪 / 腾讯 / AKShare-新浪财务·分红·K线 / 巨潮 / 百度估值）。

设计为“批量基础行情 + 单只深度数据按需抓取”：
- fetch_all_basic：新浪 hs_a 节点分页，一次拿全市场价格/PE/PB/市值（约56页）。
- fetch_detail：财务增速、TTM与5年分红、年末价、公司简介（较慢，按需或后台预热）。
- fetch_pe_history：百度股市通近5年 PE(TTM) 序列，用于历史分位。

若设置环境变量 TUSHARE_TOKEN，可在此扩展 Tushare 批量实现（预留）。
"""
import time
import datetime as dt

import requests
import pandas as pd

try:
    import akshare as ak
except ImportError:  # 允许仅跑基础行情时延迟报错
    ak = None

UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
SINA = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/"
        "json_v2.php/Market_Center.")
def window_years(today=None):
    """五年窗口 = 最近一个「有年报」的年度往前数 5 年。

    5 月起视为上一年年报已披露完（A股年报 4 月底收官），窗口含上一年；
    1–4 月仍沿用前两年，避免把还没披露的年度算进分母。
    """
    t = today or dt.date.today()
    end = t.year - 1 if t.month >= 5 else t.year - 2
    return [str(y) for y in range(end - 4, end + 1)]


YEARS = window_years()          # 例：2026-12 → ["2021".."2025"]；2027-05 → ["2022".."2026"]
BASE_YEAR = str(int(YEARS[0]) - 1)   # 窗口前一年，用于首年变动额与 CAGR 基期
YEAR_COLS = {y: f"{y}1231" for y in YEARS}


def _retry(fn, tries=2, wait=1.2, label=""):
    last = None
    for _ in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa
            last = e
            time.sleep(wait)
    print(f"  ! {label}失败: {type(last).__name__} {str(last)[:90]}", flush=True)
    return None


def prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith(("0", "2", "3")):
        return "sz"
    return "bj"


# ---------------- 全市场基础行情 ----------------
def fetch_all_basic(page_size=100, sleep=0.25, max_pages=120):
    """分页拉取新浪 hs_a（含沪深京）。返回 dict 列表。"""
    sess = requests.Session()
    sess.headers.update(UA)
    total = None
    try:
        cnt = sess.get(SINA + "getHQNodeStockCount", params={"node": "hs_a"}, timeout=10)
        total = int(cnt.text.strip().strip('"'))
    except Exception:
        pass

    rows, page = [], 1
    while page <= max_pages:
        data = _retry(lambda: sess.get(
            SINA + "getHQNodeData",
            params={"page": page, "num": page_size, "sort": "symbol",
                    "asc": 1, "node": "hs_a"}, timeout=15).json(),
            label=f"新浪第{page}页")
        if not data:
            break
        rows.extend(data)
        if len(data) < page_size:
            break
        page += 1
        time.sleep(sleep)
    print(f"新浪全市场抓取 {len(rows)} 只（接口计数 {total}）", flush=True)
    return rows


def fetch_indexes():
    idx = {"sh000001": "上证指数"}
    try:
        r = requests.get("https://qt.gtimg.cn/q=" + ",".join(idx), timeout=10)
        r.encoding = "gbk"
        out = []
        for block in r.text.strip().split(";"):
            if '="' not in block:
                continue
            f = block.split('="', 1)[1].rstrip('"').split("~")
            if len(f) < 33:
                continue
            out.append({"code": f[2], "name": f[1],
                        "price": float(f[3]), "pct": float(f[32])})
        return out
    except Exception:
        return []


def turnover_card(raw):
    """由全市场快照汇总 A股（沪深京）成交额，返回首页指数条用的卡片。"""
    amt = 0.0
    for r in raw or []:
        try:
            amt += float(r.get("amount") or 0)
        except (TypeError, ValueError):
            pass
    if amt <= 0:
        return None
    return {"code": "amount", "name": "A股成交额",
            "value_yi": round(amt / 1e8, 1), "pct": None}


# ---------------- 深度数据 ----------------
MIN_VALID_YEARS = 3      # 有效同比少于 3 年不出数（中位数会退化成单点或插值）
TINY_BASE_RATIO = 0.10   # 基期净利润不足五年峰值 10% 视为微利，该年同比剔除（防止 1 亿出头放大成几千%）


def yoy_status(yoy: dict, np: dict = None) -> dict:
    """逐年年同比的有效性：ok / neg_base（基期亏损）/ tiny_base（微利基数）/ no_base（缺基期）/ missing。"""
    yoy = yoy or {}
    np = np or {}
    peak = max([float(v) for v in np.values() if v is not None and float(v) > 0] or [0.0])
    out = {}
    for y in YEARS:
        v = yoy.get(y)
        if v is None:
            out[y] = "missing"
            continue
        if not np:
            out[y] = "ok"
            continue
        base = np.get(str(int(y) - 1))
        if base is None:
            out[y] = "no_base"
        elif float(base) <= 0:
            out[y] = "neg_base"
        elif peak > 0 and float(base) < peak * TINY_BASE_RATIO:
            out[y] = "tiny_base"
        else:
            out[y] = "ok"
    return out


def np_growth_stats(yoy: dict, np: dict = None):
    """五年同比 → (中位数, 均值, 有效年数)，只统计有效年。不足 MIN_VALID_YEARS 时前两项为 None。"""
    st = yoy_status(yoy, np)
    ys = sorted(float(yoy[y]) for y, k in st.items() if k == "ok" and yoy.get(y) is not None)
    n = len(ys)
    if n == 0:
        return None, None, 0
    med = ys[n // 2] if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2
    mean = sum(ys) / n
    if n < MIN_VALID_YEARS:
        return None, None, n
    return round(med, 2), round(mean, 2), n


def _f(x):
    try:
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return None
        v = float(x)
        return None if pd.isna(v) else v
    except (TypeError, ValueError):
        return None


def np_2020_only(code):
    """只取「窗口前一年」的归母净利润（亿元）——补基期用，让窗口首年能算出变动额。"""
    try:
        df = ak.stock_financial_abstract(symbol=code)
    except Exception:
        return None
    base_col = f"{BASE_YEAR}1231"
    if base_col not in df.columns:
        return None
    hit = df[df["指标"].astype(str).str.strip() == "归母净利润"]
    if hit.empty:
        return None
    v = _f(hit.iloc[0].get(base_col))
    return round(v / 1e8, 2) if v is not None else None


def _profit(code):
    df = ak.stock_financial_abstract(symbol=code)

    def row(m):
        hit = df[df["指标"].astype(str).str.strip() == m]
        return hit.iloc[0] if not hit.empty else None

    np_r, yoy_r = row("归母净利润"), row("归属母公司净利润增长率")
    res = {"np_yi": {}, "yoy": {}, "cagr5": None, "avg_np_growth5": None,
           "np_growth5_mean": None, "npg_valid_years": 0, "np_delta": {},
           "yoy_status": {}}
    np_base = None
    if np_r is not None:
        for y, col in YEAR_COLS.items():
            if col in df.columns:
                v = _f(np_r.get(col))
                res["np_yi"][y] = round(v / 1e8, 2) if v is not None else None
        base_col = f"{BASE_YEAR}1231"
        if base_col in df.columns:
            v = _f(np_r.get(base_col))
            np_base = round(v / 1e8, 2) if v is not None else None
    if yoy_r is not None:
        for y, col in YEAR_COLS.items():
            if col in df.columns:
                res["yoy"][y] = _f(yoy_r.get(col))
    end, start = res["np_yi"].get(YEARS[-1]), np_base
    if end and start and start > 0 and end > 0:
        res["cagr5"] = round(((end / start) ** 0.2 - 1) * 100, 2)
    # 五年利润增速：仅取有效同比（正基期、非微利）的中位数；不足 3 年不出数
    med, avg, n = np_growth_stats(res["yoy"], res["np_yi"])
    res["avg_np_growth5"] = med
    res["np_growth5_mean"] = avg
    res["npg_valid_years"] = n
    res["yoy_status"] = yoy_status(res["yoy"], res["np_yi"])
    # 逐年净利润变动额（亿元）：详情页展示"实际值"，2021 需 2020 作基期
    delta = {}
    prev = np_base
    for y in YEARS:
        cur = res["np_yi"].get(y)
        if cur is not None and prev is not None:
            delta[y] = round(cur - prev, 2)
        prev = cur if cur is not None else prev
    res["np_delta"] = delta
    res["base_year"] = BASE_YEAR
    if np_base is not None:
        res["np_2020"] = np_base      # 兼容旧字段名；实际含义是「窗口前一年基期」
    return res


def _dividend_totals(code):
    """分红配送明细（东财/巨潮口径）：按除息日年度汇总现金分红总额。

    返回 (per_year, shares_now)：
      per_year = {year: {"total_yi": 分红总额（亿元）, "shares": 除息时总股本（股）}}
      shares_now = 最近一次方案的总股本（股）
    用「总额」而非「每股」聚合，避免送转导致的每股口径漂移。
    """
    per_year, shares_now = {}, None
    try:
        df = ak.stock_fhps_detail_em(symbol=code)
    except Exception:
        return per_year, shares_now
    if df is None or df.empty:
        return per_year, shares_now

    df = df.copy()
    df["ex"] = pd.to_datetime(df.get("除权除息日"), errors="coerce")
    df["per10"] = pd.to_numeric(df.get("现金分红-现金分红比例"), errors="coerce")
    df["shares"] = pd.to_numeric(df.get("总股本"), errors="coerce")
    prog = df.get("方案进度")
    if prog is not None:
        df = df[prog.astype(str).str.contains("实施", na=False)]
    df = df[df["shares"].notna() & (df["shares"] > 0)]
    if not df.empty:
        shares_now = float(df.sort_values("ex")["shares"].iloc[-1])

    df = df[df["ex"].notna() & df["per10"].notna() & (df["per10"] > 0)]
    df["total_yi"] = df["per10"] / 10.0 * df["shares"] / 1e8
    df["year"] = df["ex"].dt.year.astype(str)
    for y, sub in df[df["year"].isin(YEARS)].groupby("year"):
        per_year[y] = {"total_yi": round(float(sub["total_yi"].sum()), 4),
                       "shares": float(sub["shares"].iloc[-1])}
    return per_year, shares_now


def _dividends(code, price, today=None):
    today = today or dt.date.today()
    out = {"dps_ttm": None, "div_yield": None, "div_events": [],
           "dividends_5y": [], "dps_5y_total": None, "div_by_year": {},
           "avg_div_yield_5y": None}
    try:
        df = ak.stock_history_dividend_detail(symbol=code, indicator="分红")
    except Exception:
        return out
    if df is None or df.empty:
        return out

    df = df[df["进度"].astype(str).str.contains("实施", na=False)].copy()
    df["ex"] = pd.to_datetime(df["除权除息日"], errors="coerce")
    df["dps"] = pd.to_numeric(df["派息"], errors="coerce") / 10.0
    df = df[df["ex"].notna() & df["dps"].notna()]

    dps_ttm = float(df[df["ex"] >= pd.Timestamp(today - dt.timedelta(days=365))]["dps"].sum())
    out["dps_ttm"] = round(dps_ttm, 4) if dps_ttm > 0 else None
    out["div_yield"] = round(dps_ttm / price * 100, 2) if price and dps_ttm > 0 else None

    five = df[df["ex"] >= pd.Timestamp(today - dt.timedelta(days=1826))].sort_values("ex", ascending=False)
    out["dividends_5y"] = [
        {"date": d.strftime("%Y-%m-%d"), "dps": round(float(p), 4)}
        for d, p in zip(five["ex"], five["dps"])]
    total5 = float(five["dps"].sum())
    out["dps_5y_total"] = round(total5, 4) if total5 > 0 else None

    for y in YEARS:
        ydf = df[df["ex"].dt.year == int(y)]
        out["div_by_year"][y] = {
            "dps": round(float(ydf["dps"].sum()), 4) if not ydf.empty else 0.0,
            "close": None, "yield": None, "total_yi": None, "mcap_yi": None}
    out["_raw_df"] = df  # 供年末价后处理
    return out



def _year_end_close(code):
    h = ak.stock_zh_a_hist_sina(symbol=prefix(code) + code,
                                start_date=f"{YEARS[0]}0101", end_date=f"{YEARS[-1]}1231")
    if h is None or h.empty:
        return {}
    h = h.copy()
    h["date"] = pd.to_datetime(h["date"])
    h["close"] = pd.to_numeric(h["close"], errors="coerce")
    wanted = {int(y) for y in YEARS}
    return {str(y): round(float(g["close"].iloc[-1]), 2)
            for y, g in h.groupby(h["date"].dt.year) if y in wanted}


def _profile(code):
    p = ak.stock_profile_cninfo(symbol=code)
    if p is None or p.empty:
        return {}
    r = p.iloc[0]
    mapping = {"所属行业": "industry", "成立日期": "found_date", "上市日期": "list_date",
               "官方网站": "website", "主营业务": "main_business",
               "机构简介": "intro", "注册地址": "reg_addr"}
    out = {}
    for cn, en in mapping.items():
        v = r.get(cn)
        s = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
        out[en] = "" if s.lower() == "nan" else s
    for k in ("found_date", "list_date"):
        if out.get(k) and " " in out[k]:
            out[k] = out[k].split(" ")[0]
    return out


def fetch_pe_history(code, period="近五年"):
    """百度股市通 PE(TTM) 序列，返回 [(YYYY-MM-DD, pe)]，升序。"""
    df = ak.stock_zh_valuation_baidu(symbol=code, indicator="市盈率(TTM)", period=period)
    if df is None or df.empty:
        return []
    df = df.copy()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"])
    df = df.sort_values("date")
    return [(str(d)[:10], round(float(v), 3)) for d, v in zip(df["date"], df["value"])]


def fetch_detail(code, price=None, mcap_yi=None):
    """聚合单只股票深度数据；任一子源失败不影响其他字段。

    5 年平均股息率口径（现价 + 分红总额）：
        avg = (Σ_{窗口5年} 现金分红总额 / 5) / 当前总市值
    分红总额取「每10股派息 / 10 × 除息时总股本」，避免送转造成的每股口径漂移；
    同时保留年末价口径 avg_div_yield_5y_ye 作为历史对照。
    """
    if price is None:
        price = _latest_price(code)
    result = {"pe_ttm": None, "np_yi": {}, "yoy": {}, "cagr5": None,
              "avg_np_growth5": None, "np_growth5_mean": None,
              "npg_valid_years": 0, "np_delta": {}, "yoy_status": {},
              "div_yield": None, "dps_ttm": None, "div_events": [],
              "dividends_5y": [], "dps_5y_total": None, "div_by_year": {},
              "avg_div_yield_5y": None, "avg_div_yield_5y_ye": None,
              "div5y_total_yi": None, "div_caliber": None, "profile": {}}

    prof = _retry(lambda: _profile(code), label=f"{code}简介")
    result["profile"] = prof or {}
    time.sleep(0.25)

    profit = _retry(lambda: _profit(code), label=f"{code}财务")
    if profit:
        result.update(profit)
    time.sleep(0.25)

    div = _retry(lambda: _dividends(code, price), label=f"{code}分红")
    if div:
        div.pop("_raw_df", None)
        result.update(div)
        time.sleep(0.25)

        totals, shares_now = _retry(lambda: _dividend_totals(code),
                                    label=f"{code}分红总额") or ({}, None)
        closes = _retry(lambda: _year_end_close(code), label=f"{code}年末价") or {}

        tot5, ylds = 0.0, []
        for y in YEARS:
            d = result["div_by_year"].get(y) or {}
            t = totals.get(y) or {}
            close = closes.get(y)
            shares = t.get("shares")
            if t.get("total_yi") is not None:
                d["total_yi"] = t["total_yi"]
            if close:
                d["close"] = close
            # 年度股息率：总额 ÷ 当年末市值（股本取除息时总股本）
            if d.get("total_yi") and close and shares:
                d["mcap_yi"] = round(shares * close / 1e8, 2)
                if d["mcap_yi"] > 0:
                    d["yield"] = round(d["total_yi"] / d["mcap_yi"] * 100, 2)
            elif d.get("dps") and close:  # 无股本数据时退化为每股/年末价
                d["yield"] = round(d["dps"] / close * 100, 2)
            if d.get("yield") is not None:
                ylds.append(d["yield"])
            if d.get("total_yi"):
                tot5 += d["total_yi"]
            result["div_by_year"][y] = d

        if ylds:
            result["avg_div_yield_5y_ye"] = round(sum(ylds) / len(ylds), 2)

        mc = mcap_yi
        if mc is None and shares_now and price:
            mc = shares_now * price / 1e8
        if tot5 > 0:
            result["div5y_total_yi"] = round(tot5, 2)
            if mc and mc > 0:
                # 现价口径：五年年均分红总额 ÷ 当前总市值
                result["avg_div_yield_5y"] = round(tot5 / 5 / mc * 100, 2)
                result["div_caliber"] = "price_now_total"
        if result["avg_div_yield_5y"] is None and ylds:
            # 兜底：总额数据缺失时退回年末价口径，并标注口径
            result["avg_div_yield_5y"] = result["avg_div_yield_5y_ye"]
            result["div_caliber"] = "year_end_fallback"
    return result



def _latest_price(code):
    try:
        r = requests.get(f"https://qt.gtimg.cn/q={prefix(code)}{code}", timeout=8)
        r.encoding = "gbk"
        f = r.text.split('="', 1)[1].rstrip('";\n').split("~")
        return float(f[3])
    except Exception:
        return None
