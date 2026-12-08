from fastapi import FastAPI
import FinanceDataReader as fdr
import pandas as pd
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

app = FastAPI()

def analyze_stock(row, start_date):
    code = str(row['Code']).zfill(6)
    name = row['Name']
    market = row['Market']
    try:
        df = fdr.DataReader(code, start_date)
        if df is None or len(df) < 16:
            return ("FAIL", None)

        low_min = df['Low'].rolling(window=14).min()
        high_max = df['High'].rolling(window=14).max()
        fast_k = ((df['Close'] - low_min) / (high_max - low_min)) * 100
        slow_k = fast_k.rolling(window=3).mean()

        latest_k = round(float(slow_k.iloc[-1]), 2)
        latest_close = int(df['Close'].iloc[-1])

        # 20~30 구간 (원하시면 <= 30 으로 변경 가능)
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

    with ThreadPoolExecutor(max_workers=25) as executor:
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
