from fastapi import FastAPI
import FinanceDataReader as fdr
import requests
import pandas as pd
import xml.etree.ElementTree as ET
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

app = FastAPI()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

def get_top_stocks(limit=200):
    # 1순위: 네이버 금융 시가총액 상위 API (KRX보다 해외 서버에서 훨씬 빠름)
    stocks = []
    half = limit // 2
    for market_code, market_name in [("KOSPI", "KOSPI"), ("KOSDAQ", "KOSDAQ")]:
        try:
            url = f"https://naver.com{market_code}?page=1&pageSize={half}"
            res = requests.get(url, headers=HEADERS, timeout=3).json()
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

    # 2순위: FinanceDataReader KRX
    try:
        df_krx = fdr.StockListing('KRX')
        top_stocks = df_krx.sort_values(by='Amount', ascending=False).head(limit)
        return [
            {"Code": str(row['Code']).zfill(6), "Name": row['Name'], "Market": row['Market']}
            for _, row in top_stocks.iterrows()
        ]
    except Exception:
        return []

def fetch_price_df(code):
    # 네이버 금융 차트 XML 단일 고속 호출 (타임아웃 2초)
    try:
        url = f"https://naver.com{code}&timeframe=day&count=30&requestType=0"
        res = requests.get(url, headers=HEADERS, timeout=2)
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
    return None

def analyze_stock(row):
    code = row['Code']
    name = row['Name']
    market = row['Market']
    try:
        df = fetch_price_df(code)
        if df is None or len(df) < 16:
            return ("FAIL", None)

        low_min = df['Low'].rolling(window=14).min()
        high_max = df['High'].rolling(window=14).max()
        
        denom = high_max - low_min
        fast_k = ((df['Close'] - low_min) / denom.replace(0, float('nan'))) * 100
        slow_k = fast_k.rolling(window=3).mean()

        if pd.isna(slow_k.iloc[-1]):
            return ("FAIL", None)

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
    now_kst = datetime.now(ZoneInfo("Asia/Seoul"))
    rows = get_top_stocks(limit=200)
    
    if not rows:
        return {"error": "종목 리스트를 불러오지 못했습니다."}

    result_list = []
    success_count = 0

    with ThreadPoolExecutor(max_workers=15) as executor:
        futures = [executor.submit(analyze_stock, row) for row in rows]
        for future in futures:
            status, res = future.result()
            if status == "OK":
                success_count += 1
            if res:
                result_list.append(res)

    return {
        "기준시간": now_kst.strftime('%Y-%m-%d %H:%M'),
        "정상조회종목수": success_count,
        "발견종목수": len(result_list),
        "종목목록": result_list
    }
