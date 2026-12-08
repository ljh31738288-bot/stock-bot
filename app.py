from fastapi import FastAPI
import FinanceDataReader as fdr
import yfinance as yf
import pandas as pd
from datetime import datetime

app = FastAPI()

@app.get("/scan")
def scan_stocks():
    # 1. 한국거래소(KRX) 거래대금 상위 300종목 목록 확보
    df_krx = fdr.StockListing('KRX')
    top_stocks = df_krx.sort_values(by='Amount', ascending=False).head(300)
    
    ticker_map = {}
    tickers = []
    for _, row in top_stocks.iterrows():
        code = str(row['Code']).zfill(6)
        market = row['Market']
        # 코스피는 .KS, 코스닥은 .KQ 붙이기
        suffix = ".KS" if market == "KOSPI" else ".KQ"
        ticker = f"{code}{suffix}"
        tickers.append(ticker)
        ticker_map[ticker] = {
            "종목명": row['Name'],
            "종목코드": code,
            "시장": market
        }

    # 2. 야후 파이낸스에서 300종목 일봉(최근 1개월치) 한 번에 일괄 다운로드
    data = yf.download(tickers, period="1mo", interval="1d", group_by="ticker", progress=False, threads=True)
    
    result_list = []
    success_count = 0

    for ticker in tickers:
        try:
            df = data[ticker].dropna()
            if len(df) < 16:
                continue
            success_count += 1

            low_min = df['Low'].rolling(window=14).min()
            high_max = df['High'].rolling(window=14).max()
            fast_k = ((df['Close'] - low_min) / (high_max - low_min)) * 100
            slow_k = fast_k.rolling(window=3).mean()

            latest_k = round(float(slow_k.iloc[-1]), 2)
            latest_close = int(round(float(df['Close'].iloc[-1])))

            if 20 <= latest_k <= 30:
                info = ticker_map[ticker]
                result_list.append({
                    "종목명": info["종목명"],
                    "종목코드": info["종목코드"],
                    "시장": info["시장"],
                    "현재가": f"{latest_close:,}원",
                    "스토캐스틱_K": latest_k
                })
        except Exception:
            continue

    return {
        "기준시간": datetime.now().strftime('%Y-%m-%d %H:%M'),
        "정상조회종목수": success_count,
        "발견종목수": len(result_list),
        "종목목록": result_list
    }