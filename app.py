from fastapi import FastAPI
import FinanceDataReader as fdr
import yfinance as yf
import requests
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

app = FastAPI()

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

@app.get("/scan")
def scan_stocks():
    now_kst = datetime.now(ZoneInfo("Asia/Seoul"))
    rows = get_top_stocks(limit=200)
    
    if not rows:
        return {"error": "종목 리스트를 불러오지 못했습니다."}

    # 야후 파이낸스용 티커 매핑 (예: 005930.KS, 247540.KQ)
    ticker_map = {}
    for r in rows:
        suffix = ".KS" if r["Market"] == "KOSPI" else ".KQ"
        ticker = f"{r['Code']}{suffix}"
        ticker_map[ticker] = r

    tickers = list(ticker_map.keys())

    # 200개 종목 일봉 데이터를 야후 파이낸스에서 한 번에 일괄 다운로드
    try:
        data = yf.download(
            tickers=tickers,
            period="2mo",
            interval="1d",
            group_by="ticker",
            threads=True,
            progress=False
        )
    except Exception as e:
        return {"error": f"야후 파이낸스 다운로드 실패: {str(e)}"}

    result_list = []
    success_count = 0

    for ticker, info in ticker_map.items():
        try:
            if ticker not in data.columns.get_level_values(0):
                continue
            df = data[ticker].dropna(subset=['High', 'Low', 'Close'])
            if len(df) < 16:
                continue

            low_min = df['Low'].rolling(window=14).min()
            high_max = df['High'].rolling(window=14).max()
            denom = high_max - low_min

            fast_k = ((df['Close'] - low_min) / denom.replace(0, float('nan'))) * 100
            slow_k = fast_k.rolling(window=3).mean()

            if pd.isna(slow_k.iloc[-1]):
                continue

            success_count += 1
            latest_k = round(float(slow_k.iloc[-1]), 2)
            latest_close = int(float(df['Close'].iloc[-1]))

            if 20 <= latest_k <= 30:
                result_list.append({
                    "종목명": info["Name"],
                    "종목코드": info["Code"],
                    "시장": info["Market"],
                    "현재가": f"{latest_close:,}원",
                    "스토캐스틱_K": latest_k
                })
        except Exception:
            continue

    return {
        "기준시간": now_kst.strftime('%Y-%m-%d %H:%M'),
        "정상조회종목수": success_count,
        "발견종목수": len(result_list),
        "종목목록": result_list
    }
