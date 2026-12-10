from fastapi import FastAPI
import FinanceDataReader as fdr
import yfinance as yf
import requests
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

app = FastAPI()

WATCHLIST = [
    {"Code": "079550", "Name": "LIG디펜스", "Market": "KOSPI", "BuyPrice": 930000},
    {"Code": "103140", "Name": "풍산", "Market": "KOSPI", "BuyPrice": 145000},
    {"Code": "090360", "Name": "로보스타", "Market": "KOSDAQ", "BuyPrice": 107000},
    {"Code": "007660", "Name": "이수페타시스", "Market": "KOSPI", "BuyPrice": 94000},
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

FALLBACK_TOP_STOCKS = [
    {"Code": "005930", "Name": "삼성전자", "Market": "KOSPI"},
    {"Code": "000660", "Name": "SK하이닉스", "Market": "KOSPI"},
    {"Code": "373220", "Name": "LG에너지솔루션", "Market": "KOSPI"},
    {"Code": "207940", "Name": "삼성바이오로직스", "Market": "KOSPI"},
    {"Code": "005380", "Name": "현대차", "Market": "KOSPI"},
    {"Code": "000270", "Name": "기아", "Market": "KOSPI"},
    {"Code": "068270", "Name": "셀트리온", "Market": "KOSPI"},
    {"Code": "105560", "Name": "KB금융", "Market": "KOSPI"},
    {"Code": "035420", "Name": "NAVER", "Market": "KOSPI"},
    {"Code": "012450", "Name": "한화에어로스페이스", "Market": "KOSPI"},
    {"Code": "042660", "Name": "한화오션", "Market": "KOSPI"},
    {"Code": "329180", "Name": "HD현대중공업", "Market": "KOSPI"},
    {"Code": "247540", "Name": "에코프로비엠", "Market": "KOSDAQ"},
    {"Code": "086520", "Name": "에코프로", "Market": "KOSDAQ"},
    {"Code": "196170", "Name": "알테오젠", "Market": "KOSDAQ"},
    {"Code": "028300", "Name": "HLB", "Market": "KOSDAQ"},
    {"Code": "277810", "Name": "레인보우로보틱스", "Market": "KOSDAQ"},
    {"Code": "058470", "Name": "리노공업", "Market": "KOSDAQ"},
]

def get_top_stocks(limit=200):
    stocks = []
    half = limit // 2
    for market_code, market_name in [("KOSPI", "KOSPI"), ("KOSDAQ", "KOSDAQ")]:
        try:
            url = f"https://naver.com{market_code}?page=1&pageSize={half}"
            res = requests.get(url, headers=HEADERS, timeout=8).json()
            for item in res.get("stocks", []):
                stocks.append({"Code": item["itemCode"], "Name": item["stockName"], "Market": market_name})
        except Exception:
            continue
    if stocks:
        return stocks, "네이버시총상위"
    try:
        df_krx = fdr.StockListing("KRX").sort_values(by="Amount", ascending=False).head(limit)
        krx_rows = [{"Code": str(r["Code"]).zfill(6), "Name": r["Name"], "Market": r["Market"]} for _, r in df_krx.iterrows()]
        if krx_rows:
            return krx_rows, "FDR_KRX"
    except Exception:
        pass
    return FALLBACK_TOP_STOCKS, "백업대표종목"

def calc_stochastic(df):
    low_min = df["Low"].rolling(window=14).min()
    high_max = df["High"].rolling(window=14).max()
    fast_k = ((df["Close"] - low_min) / (high_max - low_min).replace(0, float("nan"))) * 100
    slow_k = fast_k.rolling(window=3).mean()
    return slow_k, slow_k.rolling(window=3).mean()

def get_supply_demand(code):
    try:
        url = f"https://naver.com{code}/integration"
        deals = requests.get(url, headers=HEADERS, timeout=3).json().get("dealTrendInfos", [])[:3]
        if not deals:
            return "수급데이터없음"
        frgn_sum = sum(int(s) for d in deals if (s := str(d.get("foreignerPureBuyQuant", "0")).replace(",", "").replace("+", "")).lstrip("-").isdigit())
        org_sum = sum(int(s) for d in deals if (s := str(d.get("organPureBuyQuant", "0")).replace(",", "").replace("+", "")).lstrip("-").isdigit())
        f_tag, o_tag = f"외인 {frgn_sum:+,}주", f"기관 {org_sum:+,}주"
        if frgn_sum > 0 and org_sum > 0:
            return f"🔥쌍끌이매수 ({f_tag} / {o_tag})"
        if frgn_sum > 0 or org_sum > 0:
            return f"👍부분매수 ({f_tag} / {o_tag})"
        return f"순매도 ({f_tag} / {o_tag})"
    except Exception:
        return "수급조회생략"

@app.get("/scan")
def scan_stocks():
    now_kst = datetime.now(ZoneInfo("Asia/Seoul"))
    rows, list_source = get_top_stocks(limit=200)
    ticker_map = {f"{r['Code']}{'.KS' if r['Market'] == 'KOSPI' else '.KQ'}": r for r in rows + WATCHLIST}
    watchlist_dict = {w["Code"]: w for w in WATCHLIST}
    try:
        data = yf.download(tickers=["^KS11", "^KQ11"] + list(ticker_map.keys()), period="6mo", interval="1d", threads=True, progress=False)
    except Exception as e:
        return {"error": f"야후 다운로드 에러: {e}"}
    if data is None or data.empty:
        return {"error": "야후 파이낸스에서 빈 데이터를 반환했습니다."}

    market_status, above_ma20 = {}, 0
    for code, name in [("^KS11", "코스피"), ("^KQ11", "코스닥")]:
        try:
            s = data["Close"][code].dropna()
            curr, prev, ma20 = float(s.iloc[-1]), float(s.iloc[-2]), float(s.rolling(20).mean().iloc[-1])
            above_ma20 += int(curr >= ma20)
            market_status[name] = f"{curr:,.2f} ({round((curr - prev) / prev * 100, 2):+}% | 20일선 {'위🟢' if curr >= ma20 else '아래🔴'})"
        except Exception:
            market_status[name] = "조회불가"

    regime = "🟢 적극공략장세 (양시장 20일선 위)" if above_ma20 == 2 else ("🟡 선별적접근 (시장 혼조세)" if above_ma20 == 1 else "🔴 보수적관망 (양시장 20일선 하회 - 비중축소 권장)")
    scan_results, watchlist_results, top_codes, success_count = [], [], {r["Code"] for r in rows}, 0

    for ticker, info in ticker_map.items():
        try:
            df = pd.DataFrame({"High": data["High"][ticker], "Low": data["Low"][ticker], "Close": data["Close"][ticker], "Volume": data["Volume"][ticker]}).dropna()
            if len(df) < 30:
                continue
            slow_k, slow_d = calc_stochastic(df)
            ma20 = df["Close"].rolling(20).mean()
            vol_ma5 = df["Volume"].rolling(5).mean()
            if pd.isna(slow_k.iloc[-1]) or pd.isna(slow_d.iloc[-1]) or pd.isna(ma20.iloc[-1]):
                continue
            curr_k, prev_k, curr_d = round(float(slow_k.iloc[-1]), 2), round(float(slow_k.iloc[-2]), 2), round(float(slow_d.iloc[-1]), 2)
            curr_close, prev_close, curr_ma20 = int(float(df["Close"].iloc[-1])), int(float(df["Close"].iloc[-2])), float(ma20.iloc[-1])
            chg_pct = round((curr_close - prev_close) / prev_close * 100, 2)
            ma20_gap = round((curr_close - curr_ma20) / curr_ma20 * 100, 2)
            vol_ratio = round(float(df["Volume"].iloc[-1]) / float(vol_ma5.iloc[-2]) * 100, 1) if df["Volume"].iloc[-2] > 0 else 0

            df_w = df.resample("W-FRI").agg({"High": "max", "Low": "min", "Close": "last"}).dropna()
            weekly_aligned, weekly_note = False, "주봉하락추세"
            if len(df_w) >= 16:
                w_k, _ = calc_stochastic(df_w)
                w_ma10 = df_w["Close"].rolling(10).mean()
                if not pd.isna(w_k.iloc[-1]) and not pd.isna(w_ma10.iloc[-1]) and (float(df_w["Close"].iloc[-1]) >= float(w_ma10.iloc[-1]) or float(w_k.iloc[-1]) > float(w_k.iloc[-2])):
                    weekly_aligned, weekly_note = True, "10주선위/주봉상승"

            if info["Code"] in watchlist_dict:
                w_item = watchlist_dict[info["Code"]]
                bp = w_item.get("BuyPrice", 0)
                if bp > 0:
                    pp = round((curr_close - bp) / bp * 100, 2)
                    profit_str = f"💰수익 {pp:+}% (매수가 {bp:,}원 | 익절권)" if pp >= 15 else (f"🚨손실 {pp:+}% (매수가 {bp:,}원 | 손절주의)" if pp <= -5 else f"보유 {pp:+}% (매수가 {bp:,}원)")
                else:
                    profit_str = "관심종목(미보유)"
                tag = "🔥저점반등" if (curr_k <= 30 and curr_k > curr_d) else ("⚠️과열" if curr_k >= 75 else "관망")
                watchlist_results.append({"종목명": w_item["Name"], "현재가": f"{curr_close:,}원 ({chg_pct:+}%)", "보유수익현황": profit_str, "스토캐스틱": f"K:{curr_k}/D:{curr_d}", "20일선이격": f"{ma20_gap:+}%", "상태": tag})

            if info["Code"] in top_codes:
                success_count += 1
                if 20 <= curr_k <= 35 and (curr_k > curr_d or curr_k > prev_k) and ma20_gap >= -3.0:
                    scan_results.append({
                        "등급": "⭐A급(주봉일치)" if weekly_aligned else "📌B급(단기반등)",
                        "종목명": info["Name"], "종목코드": info["Code"], "시장": info["Market"],
                        "현재가": f"{curr_close:,}원 ({chg_pct:+}%)",
                        "스토캐스틱": f"K:{curr_k} / D:{curr_d} ({'골든크로스' if curr_k > curr_d else '상승전환'})",
                        "주봉상태": weekly_note, "20일선이격": f"{ma20_gap:+}%",
                        "거래량비율": f"{vol_ratio}%", "최근3일수급": get_supply_demand(info["Code"]),
                    })
        except Exception:
            continue

    scan_results.sort(key=lambda x: x["등급"])
    return {
        "기준시간": now_kst.strftime("%Y-%m-%d %H:%M"), "목록출처": list_source,
        "시장환경": {"종합판단": regime, "지수현황": market_status},
        "정상조회종목수": success_count, "발견종목수": len(scan_results),
        "뉴스검색어": " ".join(x["종목명"] for x in scan_results) or "코스피 코스닥 마감시황",
        "포착종목목록": scan_results, "내관심종목현황": watchlist_results,
    }
