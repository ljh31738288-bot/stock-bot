from fastapi import FastAPI
import FinanceDataReader as fdr
import yfinance as yf
import requests
import pandas as pd
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

app = FastAPI()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

def fetch_price_df(code, market, start_date):
    # 1순위: FinanceDataReader (KRX/네이버)
    try:
        df = fdr.DataReader(code, start_date)
        if df is not None and len(df) >= 16:
            return df[['High', 'Low', 'Close']]
    except Exception:
        pass

    # 2순위: 네이버 금융 차트 XML 직접 호출 (브라우저 위장)
    try:
        url = f"https://naver.com{code}&timeframe=day&count=30&requestType=0"
        res = requests.get(url, headers=HEADERS, timeout=3)
        root = ET.fromstring(res.text)
        items = root.findall('.//item')
        if len(items) >= 16:
            rows = []
            for item in items:
                p = item.attrib['data'].split('|')
                rows.append({'High': float(p[2]), 'Low': float(p[3]), 'Close': float(p[4])})
            return pd.DataFrame(rows)
    except Exception:
        pass

    # 3순위: 야후 파이낸스 (yfinance)
    try:
        suffix = ".KS" if market == "KOSPI" else ".KQ"
        df_yf = yf.download(f"{code}{suffix}", period="1mo", interval="1d", progress=False)
        if df_yf is not None and len(df_yf) >= 16:
            return df_yf[['High', 'Low', 'Close']]
    except Exception:
        pass

    return None

def analyze_stock(row, start_date):
    code = str(row['Code']).zfill(6)
    name = row['Name']
    market = row['Market']
    try:
        df = fetch_price_df(code, market, start_date)
        if df is None or len(df) < 16:
            return ("FAIL", None)

        low_min = df['Low'].rolling(window=14).min()
        high_max = df['High'].rolling(window=14).max()
        fast_k = ((df['Close'] - low_min) / (high_max - low_min)) * 100
        slow_k = fast_k.rolling(window=3).mean()

        latest_k = round(float(slow_k.iloc[-1]), 2)
        latest_close = int(float(df['Close'].iloc[-1]))

        if 20 <= latest_k <= 30:
            return ("OK", {
                "종목명": name,
                "종목코드": code,
                "시장": market,
                "현재가": f"{latest_close:,}원",
                "스토캐스틱_K": latest_k
            })
        return ("OK", None)
    except Exception:
        return ("FAIL", None)

@app.get("/scan")
def scan_stocks():
    df_krx = fdr.StockListing('KRX')
    top_stocks = df_krx.sort_values(by='Amount', ascending=False).head(300)
    rows = [row for _, row in top_stocks.iterrows()]
    start_date = (datetime.now() - timedelta(days=45)).strftime('%Y-%m-%d')

    result_list = []
    success_count = 0

    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(analyze_stock, row, start_date) for row in rows]
        for future in futures:
            status, res = future.result()
            if status == "OK":
                success_count += 1
            if res:
                result_list.append(res)

    return {
        "기준시간": datetime.now().strftime('%Y-%m-%d %H:%M'),
        "정상조회종목수": success_count,
        "발견종목수": len(result_list),
        "종목목록": result_list
    }
