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
                stocks.append({
                    "Code": item["itemCode"],
                    "Name": item["stockName"],
                    "Market": market_name,
                })
        except Exception:
            continue
    if stocks:
        return stocks, "네이버시총상위"

    try:
        df_krx = fdr.StockListing("KRX")
        top_stocks = df_krx.sort_values(by="Amount", ascending=False).head(limit)
        krx_rows = [
            {"Code": str(row["Code"]).zfill(6), "Name": row["Name"], "Market": row["Market"]}
            for _, row in top_stocks.iterrows()
        ]
        if krx_rows:
            return krx_rows, "FDR_KRX"
    except Exception:
        pass

    return FALLBACK_TOP_STOCKS, "백업대표종목"


def calc_stochastic(df):
    low_min = df["Low"].rolling(window=14).min()
    high_max = df["High"].rolling(window=14).max()
    denom = high_max - low_min
    fast_k = ((df["Close"] - low_min) / denom.replace(0, float("nan"))) * 100
    slow_k = fast_k.rolling(window=3).mean()
    slow_d = slow_k.rolling(window=3).mean()
    return slow_k, slow_d


def get_supply_demand(code):
    try:
        url = f"https://naver.com{code}/integration"
        res = requests.get(url, headers=HEADERS, timeout=3).json()
        deals = res.get("dealTrendInfos", [])[:3]
        if not deals:
            return "수급데이터없음"

        frgn_sum = 0
        org_sum = 0
        for d in deals:
            frgn_str = str(d.get("foreignerPureBuyQuant", "0")).replace(",", "").replace("+", "")
            org_str = str(d.get("organPureBuyQuant", "0")).replace(",", "").replace("+", "")
            frgn_sum += int(frgn_str) if frgn_str.lstrip("-").isdigit() else 0
            org_sum += int(org_str) if org_str.lstrip("-").isdigit() else 0

        f_tag = f"외인 {'+' if frgn_sum > 0 else ''}{frgn_sum:,}주"
        o_tag = f"기관 {'+' if org_sum > 0 else ''}{org_sum:,}주"

        if frgn_sum > 0 and org_sum > 0:
            return f"🔥쌍끌이매수 ({f_tag} / {o_tag})"
        elif frgn_sum > 0 or org_sum > 0:
            return f"👍부분매수 ({f_tag} / {o_tag})"
        else:
            return f"순매도 ({f_tag} / {o_tag})"
    except Exception:
        return "수급조회생략"


@app.get("/scan")
def scan_stocks():
    now_kst = datetime.now(ZoneInfo("Asia/Seoul"))
    rows, list_source = get_top_stocks(limit=200)

    index_tickers = ["^KS11", "^KQ11"]
    ticker_map = {}
    watchlist_dict = {w["Code"]: w for w in WATCHLIST}

    for r in rows + WATCHLIST:
        suffix = ".KS" if r["Market"] == "KOSPI" else ".KQ"
        ticker = f"{r['Code']}{suffix}"
        ticker_map[ticker] = r

    all_tickers = index_tickers + list(ticker_map.keys())

    try:
        data = yf.download(
            tickers=all_tickers,
            period="6mo",
            interval="1d",
            threads=True,
            progress=False,
        )
    except Exception as e:
        return {"error": f"야후 다운로드 에러: {str(e)}"}

    if data is None or data.empty:
        return {"error": "야후 파이낸스에서 빈 데이터를 반환했습니다."}

    market_status = {}
    above_ma20_count = 0
    for idx_code, idx_name in [("^KS11", "코스피"), ("^KQ11", "코스닥")]:
        try:
            idx_close = data["Close"][idx_code].dropna()
            curr_idx = float(idx_close.iloc[-1])
            prev_idx = float(idx_close.iloc[-2])
            idx_ma20 = float(idx_close.rolling(window=20).mean().iloc[-1])
            idx_chg = round(((curr_idx - prev_idx) / prev_idx) * 100, 2)
            is_above = curr_idx >= idx_ma20
            if is_above:
                above_ma20_count += 1
            market_status[idx_name] = f"{curr_idx:,.2f} ({idx_chg:+}% | 20일선 {'위🟢' if is_above else '아래🔴'})"
        except Exception:
            market_status[idx_name] = "조회불가"

    if above_ma20_count == 2:
        regime = "🟢 적극공략장세 (양시장 20일선 위)"
    elif above_ma20_count == 1:
        regime = "🟡 선별적접근 (시장 혼조세)"
    else:
        regime = "🔴 보수적관망 (양시장 20일선 하회 - 비중축소 권장)"

    scan_results = []
    watchlist_results = []
    top_codes = {r["Code"] for r in rows}
    success_count = 0

    for ticker, info in ticker_map.items():
        try:
            df = pd.DataFrame({
                "High": data["High"][ticker],
                "Low": data["Low"][ticker],
                "Close": data["Close"][ticker],
                "Volume": data["Volume"][ticker],
            }).dropna()

            if len(df) < 30:
                continue

            slow_k, slow_d = calc_stochastic(df)
            ma20 = df["Close"].rolling(window=20).mean()
            vol_ma5 = df["Volume"].rolling(window=5).mean()

            if pd.isna(slow_k.iloc[-1]) or pd.isna(slow_d.iloc[-1]) or pd.isna(ma20.iloc[-1]):
                continue

            curr_k = round(float(slow_k.iloc[-1]), 2)
            prev_k = round(float(slow_k.iloc[-2]), 2)
            curr_d = round(float(slow_d.iloc[-1]), 2)
            curr_close = int(float(df["Close"].iloc[-1]))
            prev_close = int(float(df["Close"].iloc[-2]))
            curr_ma20 = float(ma20.iloc[-1])

            change_pct = round(((curr_close - prev_close) / prev_close) * 100, 2)
            ma20_gap = round(((curr_close - curr_ma20) / curr_ma20) * 100, 2)
            vol_ratio = (
                round((float(df["Volume"].iloc[-1]) / float(vol_ma5.iloc[-2])) * 100, 1)
                if df["Volume"].iloc[-2] > 0
                else 0
            )

            df_weekly = df.resample("W-FRI").agg({
                "High": "max",
                "Low": "min",
                "Close": "last",
            }).dropna()

            weekly_aligned = False
            weekly_note = "주봉하락추세"
            if len(df_weekly) >= 16:
                w_k, w_d = calc_stochastic(df_weekly)
                w_ma10 = df_weekly["Close"].rolling(window=10).mean()
                if not pd.isna(w_k.iloc[-1]) and not pd.isna(w_ma10.iloc[-1]):
                    is_above_w_ma10 = float(df_weekly["Close"].iloc[-1]) >= float(w_ma10.iloc[-1])
                    is_w_k_up = float(w_k.iloc[-1]) > float(w_k.iloc[-2])
                    if is_above_w_ma10 or is_w_k_up:
                        weekly_aligned = True
                        weekly_note = "10주선위/주봉상승"

            if info["Code"] in watchlist_dict:
                w_item = watchlist_dict[info["Code"]]
                buy_price = w_item.get("BuyPrice", 0)

                profit_str = "관심종목(미보유)"
                if buy_price > 0:
                    profit_pct = round(((curr_close - buy_price) / buy_price) * 100, 2)
                    if profit_pct >= 15.0:
                        profit_str = f"💰수익 {profit_pct:+}% (매수가 {buy_price:,}원 | 익절권)"
                    elif profit_pct <= -5.0:
                        profit_str = f"🚨손실 {profit_pct:+}% (매수가 {buy_price:,}원 | 손절주의)"
                    else:
                        profit_str = f"보유 {profit_pct:+}% (매수가 {buy_price:,}원)"

                status_tag = "관망"
                if curr_k <= 30 and curr_k > curr_d:
                    status_tag = "🔥저점반등"
                elif curr_k >= 75:
                    status_tag = "⚠️과열"

                watchlist_results.append({
                    "종목명": w_item["Name"],
                    "현재가": f"{curr_close:,}원 ({change_pct:+}%)",
                    "보유수익현황": profit_str,
                    "스토캐스틱": f"K:{curr_k}/D:{curr_d}",
                    "20일선이격": f"{ma20_gap:+}%",
                    "상태": status_tag,
                })

            if info["Code"] in top_codes:
                success_count += 1
                cond_stoch_zone = 20 <= curr_k <= 35
                cond_momentum = (curr_k > curr_d) or (curr_k > prev_k)
                cond_trend = ma20_gap >= -3.0

                if cond_stoch_zone and cond_momentum and cond_trend:

supply_info = get_supply_demand(info["Code"])
grade = "⭐A급(주봉일치)" if weekly_aligned else "📌B급(단기반등)"
signal_type = "골든크로스" if curr_k > curr_d else "상승전환"
scan_results.append({
"등급": grade,
"종목명": info["Name"],
"종목코드": info["Code"],
"시장": info["Market"],
"현재가": f"{curr_close:,}원 ({change_pct:+}%)",
"스토캐스틱": f"K:{curr_k} / D:{curr_d} ({signal_type})",
"주봉상태": weekly_note,
"20일선이격": f"{ma20_gap:+}%",
"거래량비율": f"{vol_ratio}%",
"최근3일수급": supply_info,
})
except Exception:
continue
scan_results.sort(key=lambda x: x["등급"])
search_keywords = (
" ".join([item["종목명"] for item in scan_results])
if scan_results
else "코스피 코스닥 마감시황"
)
return {
"목록출처": list_source,
"기준시간": now_kst.strftime("%Y-%m-%d %H:%M"),
"시장환경": {
"종합판단": regime,
"지수현황": market_status,
},
"정상조회종목수": success_count,
"발견종목수": len(scan_results),
"뉴스검색어": search_keywords,
"포착종목목록": scan_results,
"내관심종목현황": watchlist_results,
}
