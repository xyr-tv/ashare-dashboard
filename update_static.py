#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
静态站点数据生成器（GitHub Actions / 本地均可运行，无需数据库）。

产物（分片，首屏只拉 100 只）：
  docs/data/idx/meta.json       元信息：日期、总数、分片数、指数条
  docs/data/idx/{i}.json        第 i 片，每片 100 只（按市值降序，大盘股在前）
  docs/data/deep/{code}.json    单只股票深度数据 + PE 历史（前端点开时按需加载）

增量策略：
  - 全市场行情每次全量刷新；
  - 深度数据按“从未回填（市值优先）→ 最久未更新”挑选，每日限量，逐步覆盖全市场；
  - 已生成的 deep JSON 即持久状态，GitHub Actions 每次 checkout 后增量更新并提交。

用法：
  python update_static.py                         # 全市场行情 + 120 只深度
  python update_static.py --detail-limit 300
  python update_static.py --basic-only
  python update_static.py --codes 601398,600519
  python update_static.py --from-sqlite ../a_share_app/data/ashare.db   # 从旧库导出种子
"""
import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path

import fetchers

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "docs" / "data"
DEEP_DIR = DATA_DIR / "deep"
IDX_DIR = DATA_DIR / "idx"

SHARD_SIZE = 100  # 每片股票数：首屏只加载第 0 片

DEEP_KEYS = ["pe_ttm", "div_yield_ttm", "avg_div_yield_5y", "dps_ttm",
             "div5y_total_yi", "avg_np_growth5", "cagr5"]


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def last_weekday(d=None):
    d = d or dt.date.today()
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d.isoformat()


def atomic_write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return default
    return default


def pe_stats(series):
    if not series:
        return None
    vals = [v for _, v in series if v and v > 0]
    if not vals:
        return None
    cur = vals[-1]
    return {
        "current": round(cur, 2),
        "percentile": round(100 * sum(v <= cur for v in vals) / len(vals), 1),
        "min": round(min(vals), 2),
        "median": round(statistics.median(vals), 2),
        "max": round(max(vals), 2),
        "points": len(vals),
        "start_date": series[0][0],
        "end_date": series[-1][0],
    }


def normalize_detail(d: dict) -> dict:
    """统一 fetchers.fetch_detail（np_yi/dividends_5y）与 SQLite 导出（np/div5）的字段。"""
    np_obj = d.get("np", d.get("np_yi", {})) or {}
    div5 = d.get("div5", d.get("dividends_5y", [])) or []
    return {
        "pe_ttm": d.get("pe_ttm"),
        "div_yield_ttm": d.get("div_yield_ttm", d.get("div_yield")),
        "avg_div_yield_5y": d.get("avg_div_yield_5y"),
        "avg_div_yield_5y_ye": d.get("avg_div_yield_5y_ye"),
        "div_caliber": d.get("div_caliber"),
        "dps_ttm": d.get("dps_ttm"),
        "dps_5y_total": d.get("dps_5y_total"),
        "div5y_total_yi": d.get("div5y_total_yi"),
        "avg_np_growth5": d.get("avg_np_growth5"),
        "cagr5": d.get("cagr5"),
        "np": np_obj,
        "yoy": d.get("yoy", {}) or {},
        "div_by_year": d.get("div_by_year", {}) or {},
        "div_events": d.get("div_events", []) or [],
        "div5": div5,
        "profile": d.get("profile", {}) or {},
    }


def deep_summary(rec: dict):
    return {k: rec.get(k) for k in DEEP_KEYS}


def existing_deep_codes():
    if not DEEP_DIR.exists():
        return {}
    out = {}
    for f in DEEP_DIR.glob("*.json"):
        obj = read_json(f) or {}
        out[f.stem] = obj.get("updated_at") or ""
    return out


def pick_codes(basic_rows, limit, explicit=None):
    if explicit:
        return [c.strip() for c in explicit.split(",") if c.strip()]
    if limit <= 0:
        return []
    have = existing_deep_codes()
    # 市值降序（新浪 mktcap 单位万元）
    rows = sorted(basic_rows, key=lambda r: _num(r.get("mktcap")) or 0, reverse=True)
    all_codes = [str(r.get("code")) for r in rows if r.get("code")]
    missing = [c for c in all_codes if c not in have]
    stale = sorted(
        [c for c in all_codes if c in have],
        key=lambda c: have.get(c, ""),  # 最久未更新（字符串时间可排序）
    )
    return (missing + stale)[:limit]


def _num(x):
    try:
        if x in (None, "", "null"):
            return None
        return float(x)
    except (TypeError, ValueError):
        return None


def build_index_records(basic_rows, deep_map):
    """deep_map: code -> deep 记录（含摘要字段）。"""
    records = []
    for r in basic_rows:
        code = str(r.get("code"))
        mc = (_num(r.get("mktcap")) or 0) / 1e4 or None  # 万元 -> 亿元
        nmc = (_num(r.get("nmc")) or 0) / 1e4 or None
        deep = deep_map.get(code)
        rec = {
            "code": code,
            "symbol": r.get("symbol"),
            "name": r.get("name"),
            "price": _num(r.get("trade")),
            "pct": _num(r.get("changepercent")),
            "pe": _num(r.get("per")),
            "pb": _num(r.get("pb")),
            "mcap_yi": round(mc, 2) if mc else None,
            "nmc_yi": round(nmc, 2) if nmc else None,
            "turnover": _num(r.get("turnoverratio")),
            "div_yield_ttm": None,
            "avg_div_yield_5y": None,
            "avg_np_growth5": None,
            "cagr5": None,
            "deep": False,
            "detail_updated_at": None,
        }
        if deep:
            rec.update({k: deep.get(k) for k in
                        ("div_yield_ttm", "avg_div_yield_5y",
                         "cagr5", "div5y_total_yi")})
            # 五年利润增速一律按逐年同比的中位数现算：
            # 老库里的 avg_np_growth5 可能是均值口径，切中位数后不必重抓全体深度数据
            med, mean, nval = fetchers.np_growth_stats(deep.get("yoy"), deep.get("np"))
            rec["avg_np_growth5"] = med
            rec["np_growth5_mean"] = mean
            rec["npg_valid_years"] = nval
            rec["np_delta"] = np_delta(deep)
            rec["yoy_status"] = (deep.get("yoy_status")
                                 or fetchers.yoy_status(deep.get("yoy"), deep.get("np")))
            rec["deep"] = True
            rec["detail_updated_at"] = deep.get("updated_at")
        records.append(rec)
    return records


def np_delta(deep: dict) -> dict:
    """逐年归母净利润变动额（亿元）。2021 年需 2020 年作基期，缺则当年留空。"""
    if not deep:
        return {}
    if deep.get("np_delta"):
        return deep["np_delta"]
    npv = deep.get("np") or {}
    prev = deep.get("np_2020")
    out = {}
    for y in ("2021", "2022", "2023", "2024", "2025"):
        cur = npv.get(y)
        if cur is not None and prev is not None:
            out[y] = round(float(cur) - float(prev), 2)
        if cur is not None:
            prev = cur
    return out


def depth_key(rec):
    """分片顺序：大市值在前（深度回填也按市值优先，首屏看到的就是最常看的股票）。"""
    mc = rec.get("mcap_yi")
    return (1 if mc is None else 0, -(mc or 0))


def write_shards(index_obj: dict) -> int:
    """把全市场快照切成 SHARD_SIZE 一片的静态文件；删除旧的单文件 index.json。"""
    stocks = sorted(index_obj.get("stocks") or [], key=depth_key)
    IDX_DIR.mkdir(parents=True, exist_ok=True)
    for old in IDX_DIR.glob("*.json"):
        old.unlink()
    shards = math.ceil(len(stocks) / SHARD_SIZE) if stocks else 0
    for i in range(shards):
        atomic_write_json(IDX_DIR / f"{i}.json", stocks[i * SHARD_SIZE:(i + 1) * SHARD_SIZE])
    meta = {
        "generated_at": index_obj.get("generated_at"),
        "trade_date": index_obj.get("trade_date"),
        "window": index_obj.get("window") or {"years": fetchers.YEARS,
                                              "base_year": fetchers.BASE_YEAR},
        "count": len(stocks),
        "indexes": index_obj.get("indexes") or [],
        "shard_size": SHARD_SIZE,
        "shards": shards,
        "deep_count": sum(1 for s in stocks if s.get("deep")),
    }
    atomic_write_json(IDX_DIR / "meta.json", meta)
    legacy = DATA_DIR / "index.json"
    if legacy.exists():
        legacy.unlink()
    return shards


def backfill_base2020(limit: int, deep_cache: dict):
    """老深度里没有 2020 年净利润的，补抓一个基期值，顺带补齐 np_delta / 有效年数。"""
    if limit <= 0:
        return 0
    todo = [c for c, d in deep_cache.items()
            if d.get("np_2020") is None
            and (d.get("np") or {}).get(fetchers.BASE_YEAR) is None]
    todo.sort(key=lambda c: deep_cache[c].get("updated_at") or "")
    todo = todo[:limit]
    if not todo:
        print(">> 2020 基期已齐全，无需补抓", flush=True)
        return 0
    print(f">> 补 2020 基期 {len(todo)} 只 ...", flush=True)
    done = 0
    for i, code in enumerate(todo, 1):
        try:
            v = fetchers.np_2020_only(code)
            time.sleep(0.25)
            if v is None:
                print(f"[{i}/{len(todo)}] {code} 无 2020 年报数据", flush=True)
                continue
            d = deep_cache[code]
            d["np_2020"] = v
            d["base_year"] = fetchers.BASE_YEAR
            d.setdefault("np", {})[fetchers.BASE_YEAR] = v
            med, mean, nval = fetchers.np_growth_stats(d.get("yoy"), d.get("np"))
            d["avg_np_growth5"] = med
            d["np_growth5_mean"] = mean
            d["npg_valid_years"] = nval
            d["np_delta"] = np_delta(d)
            d["yoy_status"] = fetchers.yoy_status(d.get("yoy"), d.get("np"))
            atomic_write_json(DEEP_DIR / f"{code}.json", d)
            done += 1
            if i % 20 == 0 or i == len(todo):
                print(f"[{i}/{len(todo)}] 已补 {done} 只（{code} 2020={v} 亿）", flush=True)
        except Exception as e:  # noqa
            print(f"[{i}/{len(todo)}] {code} 补基期失败: {type(e).__name__}", flush=True)
    print(f">> 补基期完成 {done}/{len(todo)}", flush=True)
    return done


def update_online(args):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DEEP_DIR.mkdir(parents=True, exist_ok=True)

    print(">> 抓取全市场行情 ...", flush=True)
    raw = fetchers.fetch_all_basic()
    if not raw:
        print("!! 全市场行情为空，终止（避免覆盖已有 index）", file=sys.stderr)
        sys.exit(1)

    # 已有深度（用于合并摘要 + 决定更新顺序）
    deep_cache = {}
    for code, _ts in existing_deep_codes().items():
        obj = read_json(DEEP_DIR / f"{code}.json")
        if obj:
            deep_cache[code] = obj

    codes = pick_codes(raw, args.detail_limit, args.codes)
    if not args.basic_only and codes:
        print(f">> 更新深度数据 {len(codes)} 只 ...", flush=True)
        price_map = {str(r.get("code")): _num(r.get("trade")) for r in raw}
        for i, code in enumerate(codes, 1):
            try:
                detail = normalize_detail(fetchers.fetch_detail(code, price=price_map.get(code)))
                series = fetchers.fetch_pe_history(code)
                time.sleep(0.3)
                rec = {
                    "code": code,
                    "updated_at": now_str(),
                    **detail,
                    "pe": {"stats": pe_stats(series),
                           "series": [{"date": d, "pe": v} for d, v in series]},
                }
                atomic_write_json(DEEP_DIR / f"{code}.json", rec)
                deep_cache[code] = rec
                print(f"[{i}/{len(codes)}] {code} 息TTM={rec['div_yield_ttm']} "
                      f"5均={rec['avg_div_yield_5y']} PE点={len(series)}", flush=True)
            except Exception as e:  # noqa
                print(f"[{i}/{len(codes)}] {code} 失败: {type(e).__name__} {str(e)[:100]}",
                      flush=True)

    if not args.basic_only:
        backfill_base2020(getattr(args, "base_limit", 0), deep_cache)

    indexes = []
    try:
        indexes = fetchers.fetch_indexes()
    except Exception:
        pass
    tv = fetchers.turnover_card(raw)
    if tv:
        indexes = indexes + [tv]

    stocks = build_index_records(raw, deep_cache)
    index_obj = {
        "generated_at": now_str(),
        "trade_date": last_weekday(),
        "count": len(stocks),
        "window": {"years": fetchers.YEARS, "base_year": fetchers.BASE_YEAR},
        "indexes": indexes,
        "stocks": stocks,
    }
    shards = write_shards(index_obj)
    deep_n = sum(1 for s in stocks if s["deep"])
    print(f">> 完成：{len(stocks)} 只，深度 {deep_n} 只，分 {shards} 片 -> {IDX_DIR}",
          flush=True)



def export_from_sqlite(db_path: Path):
    """从既有 SQLite 库导出为静态 JSON 种子（不联网）。"""
    import sqlite3
    if not db_path.exists():
        print(f"!! 找不到数据库 {db_path}", file=sys.stderr)
        sys.exit(1)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DEEP_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    def loads(s, default):
        try:
            return json.loads(s) if s else default
        except json.JSONDecodeError:
            return default

    rows = conn.execute("SELECT * FROM stocks").fetchall()
    stocks = []
    for r in rows:
        d = dict(r)
        deep = bool(d.get("detail_updated_at"))
        rec = {
            "code": d["code"], "symbol": d.get("symbol"), "name": d.get("name"),
            "price": d.get("price"), "pct": d.get("pct"), "pe": d.get("pe"),
            "pb": d.get("pb"), "mcap_yi": d.get("mcap_yi"), "nmc_yi": d.get("nmc_yi"),
            "turnover": d.get("turnover"),
            "div_yield_ttm": d.get("div_yield_ttm"),
            "avg_div_yield_5y": d.get("avg_div_yield_5y"),
            "cagr5": d.get("cagr5"),
            "deep": deep, "detail_updated_at": d.get("detail_updated_at"),
        }
        stocks.append(rec)
        if deep:
            series = [(x["date"], x["pe"]) for x in conn.execute(
                "SELECT date,pe FROM pe_history WHERE code=? ORDER BY date", (d["code"],))]
            deep_obj = {
                "code": d["code"], "updated_at": d.get("detail_updated_at"),
                "pe_ttm": d.get("pe_ttm"), "div_yield_ttm": d.get("div_yield_ttm"),
                "avg_div_yield_5y": d.get("avg_div_yield_5y"),
                "dps_ttm": d.get("dps_ttm"), "dps_5y_total": d.get("dps_5y_total"),
                "cagr5": d.get("cagr5"),
                "np": loads(d.get("np_json"), {}),
                "yoy": loads(d.get("yoy_json"), {}),
                "div_by_year": loads(d.get("div_year_json"), {}),
                "div_events": loads(d.get("div_events_json"), []),
                "div5": loads(d.get("div5_json"), []),
                "profile": loads(d.get("profile_json"), {}),
                "pe": {"stats": pe_stats(series),
                        "series": [{"date": a, "pe": b} for a, b in series]},
            }
            atomic_write_json(DEEP_DIR / f"{d['code']}.json", deep_obj)

    meta = {x["k"]: x["v"] for x in conn.execute("SELECT k,v FROM meta")}
    indexes = fetchers.fetch_indexes() if "--with-index" in sys.argv else []
    index_obj = {
        "generated_at": now_str(),
        "trade_date": meta.get("trade_date", last_weekday()),
        "count": len(stocks),
        "indexes": indexes,
        "stocks": stocks,
    }
    shards = write_shards(index_obj)
    print(f">> 从 SQLite 导出 {len(stocks)} 只，深度 "
          f"{sum(s['deep'] for s in stocks)} 只，分 {shards} 片 -> {IDX_DIR}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--detail-limit", type=int, default=120)
    ap.add_argument("--codes", default="")
    ap.add_argument("--basic-only", action="store_true")
    ap.add_argument("--base-limit", type=int, default=600,
                    help="每次补抓 2020 年基期的只数上限（0=不补；--basic-only 时无效）")
    ap.add_argument("--from-sqlite", default="")
    args = ap.parse_args()
    if args.from_sqlite:
        export_from_sqlite(Path(args.from_sqlite))
    else:
        update_online(args)


if __name__ == "__main__":
    main()
