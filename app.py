from fastapi import FastAPI
import FinanceDataReader as fdr
import yfinance as yf
import requests
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

app = FastAPI()

# ★ 3순위: 나만의 관심/보유 종목 리스트 (원하는 종목코드로 수정하세요)
WATCHLIST = [
    {"Code": "103140", "Name": "풍산", "Market": "KOSPI"},
    {"Code": "079550", "Name": "LIG디펜스에어로스페이스", "Market": "KOSPI"},
    {"Code": "090360", "Name": "로보스타", "Market": "KOSDAQ"},
    {"Code": "007660", "Name": "이수페타시스", "Market": "KOSPI"},
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

def get_top_stocks(limit=200):
    stocks = []
    half = limit // 2
    for market_code, market_name in [("KOSPI", "KOSPI"), ("KOSDAQ", "KOSDAQ")]:
        try:
            url = f"https://naver.com{market_code}?page=1&pageSize={half}"
            res = requests.get(url, headers=HEADERS, timeout=5).json()
            for item in res.get('stocks', []):
                stocks.append({
                    "Code": item['itemCode'],
                    "Name": item['stockName'],
                    "Market": market_name
                })
        except Exception:
            continue
    if stocks:
        return stocks

    try:
        df_krx = fdr.StockListing('KRX')
        top_stocks = df_krx.sort_values(by='Amount', ascending=False).head(limit)
        return [
            {"Code": str(row['Code']).zfill(6), "Name": row['Name'], "Market": row['Market']}
            for _, row in top_stocks.iterrows()
        ]
    except Exception:
        return []

def calc_indicators(df):
    # 스토캐스틱 Slow (14, 3, 3)
    low_min = df['Low'].rolling(window=14).min()
    high_max = df['High'].rolling(window=14).max()
    denom = high_max - low_min

    fast_k = ((df['Close'] - low_min) / denom.replace(0, float('nan'))) * 100
    slow_k = fast_k.rolling(window=3).mean()
    slow_d = slow_k.rolling(window=3).mean()

    # 20일 이동평균선 & 거래량 5일 평균
    ma20 = df['Close'].rolling(window=20).mean()
    vol_ma5 = df['Volume'].rolling(window=5).mean() if 'Volume' in df.columns else None

    return slow_k, slow_d, ma20, vol_ma5

@app.get("/scan")
def scan_stocks():
    now_kst = datetime.now(ZoneInfo("Asia/Seoul"))
    rows = get_top_stocks(limit=200)
    
    if not rows:
        return {"error": "종목 리스트를 불러오지 못했습니다."}

    # 상위 200개 + 내 관심종목(WATCHLIST) 통합 티커 생성
    ticker_map = {}
    for r in rows + WATCHLIST:
        suffix = ".KS" if r["Market"] == "KOSPI" else ".KQ"
        ticker = f"{r['Code']}{suffix}"
        ticker_map[ticker] = r

    tickers = list(ticker_map.keys())

    try:
        data = yf.download(
            tickers=tickers,
            period="3mo",
            interval="1d",
            threads=True,
            progress=False
        )
    except Exception as e:
        return {"error": f"야후 다운로드 에러: {str(e)}"}

    if data is None or data.empty:
        return {"error": "야후 파이낸스에서 빈 데이터를 반환했습니다."}

    scan_results = []
    watchlist_results = []
    watchlist_codes = {w["Code"] for w in WATCHLIST}
    top_codes = {r["Code"] for r in rows}
    success_count = 0

    for ticker, info in ticker_map.items():
        try:
            df = pd.DataFrame({
                'High': data['High'][ticker],
                'Low': data['Low'][ticker],
                'Close': data['Close'][ticker],
                'Volume': data['Volume'][ticker]
            }).dropna()

            if len(df) < 22:
                continue

            slow_k, slow_d, ma20, vol_ma5 = calc_indicators(df)

            if pd.isna(slow_k.iloc[-1]) or pd.isna(slow_d.iloc[-1]) or pd.isna(ma20.iloc[-1]):
                continue

            curr_k = round(float(slow_k.iloc[-1]), 2)
            prev_k = round(float(slow_k.iloc[-2]), 2)
            curr_d = round(float(slow_d.iloc[-1]), 2)
            curr_close = int(float(df['Close'].iloc[-1]))
            prev_close = int(float(df['Close'].iloc[-2]))
            curr_ma20 = float(ma20.iloc[-1])

            change_pct = round(((curr_close - prev_close) / prev_close) * 100, 2)
            ma20_gap = round(((curr_close - curr_ma20) / curr_ma20) * 100, 2)
            vol_ratio = round((float(df['Volume'].iloc[-1]) / float(vol_ma5.iloc[-2])) * 100, 1) if vol_ma5 is not None and df['Volume'].iloc[-2] > 0 else 0

            # 3순위: 관심종목 리포트 수집
            if info["Code"] in watchlist_codes:
                status_tag = "관망"
                if curr_k <= 30 and curr_k > curr_d:
                    status_tag = "🔥저점반등신호"
                elif curr_k >= 75:
                    status_tag = "⚠️과열구간"

                watchlist_results.append({
                    "종목명": info["Name"],
                    "종목코드": info["Code"],
                    "현재가": f"{curr_close:,}원 ({change_pct:+}%)",
                    "스토캐스틱": f"K:{curr_k} / D:{curr_d}",
                    "20일선이격": f"{ma20_gap:+}%",
                    "상태": status_tag
                })

            # 1순위: 시장 스캔 (상위 200개 대상 정밀 필터)
            if info["Code"] in top_codes:
                success_count += 1
                
                # 조건 1: 스토캐스틱 과매도 탈출 구간 (20 <= K <= 35)
                cond_stoch_zone = (20 <= curr_k <= 35)
                # 조건 2: 골든크로스(K > D) 또는 전일 대비 K 상승 전환
                cond_momentum = (curr_k > curr_d) or (curr_k > prev_k)
                # 조건 3: 주가가 20일선 대비 -3% 이상 위치 (급락 역배열 회피)
                cond_trend = (ma20_gap >= -3.0)

                if cond_stoch_zone and cond_momentum and cond_trend:
                    signal_type = "골든크로스" if curr_k > curr_d else "상승전환"
                    scan_results.append({
                        "종목명": info["Name"],
                        "종목코드": info["Code"],
                        "시장": info["Market"],
                        "현재가": f"{curr_close:,}원 ({change_pct:+}%)",
                        "스토캐스틱": f"K:{curr_k} / D:{curr_d} ({signal_type})",
                        "20일선이격": f"{ma20_gap:+}%",
                        "거래량비율": f"{vol_ratio}%"
                    })
        except Exception:
            continue

    return {
        "기준시간": now_kst.strftime('%Y-%m-%d %H:%M'),
        "정상조회종목수": success_count,
        "발견종목수": len(scan_results),
        "포착종목목록": scan_results,
        "내관심종목현황": watchlist_results
    }
