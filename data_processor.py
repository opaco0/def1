import math
import config
from datetime import datetime

def process_candles(raw):
    return [{"ts": float(c[0])/1000, "o": float(c[1]), "h": float(c[2]), "l": float(c[3]), "c": float(c[4]), "v": float(c[5])} for c in raw]

def process_trades(aggregated_list):
    out = []
    for entry in aggregated_list:
        source, raw = entry["source"], entry["trades"]
        if not raw: continue
        
        # Gestione dati formattati dal WSManager
        if any(ex in source for ex in ["kraken", "bybit", "binance_futures"]):
            for t in raw:
                raw_ts = t["ts"]
                
                try:
                    if isinstance(raw_ts, str):
                        ts_val = datetime.fromisoformat(raw_ts.replace('Z', '+00:00')).timestamp()
                    else:
                        ts_val = float(raw_ts) / 1000.0 if float(raw_ts) > 1e11 else float(raw_ts)
                except Exception as e:
                    ts_val = datetime.now().timestamp()

                out.append({
                    "ts": ts_val,
                    "p": float(t["p"]),
                    "q": float(t["q"]),
                    "buy": t["buy"]
                })
        else:
            # Fallback per sorgenti REST (es. OKX)
            try:
                if "okx" in source:
                    for t in raw.get("data", []):
                        out.append({
                            "ts": float(t["ts"]) / 1000.0, 
                            "p": float(t["px"]), 
                            "q": float(t["sz"]), 
                            "buy": t["side"] == "buy"
                        })
            except: continue
    return out

def process_book(aggregated_list):
    merged_bids = {}
    merged_asks = {}
    
    for entry in aggregated_list:
        source, book = entry["source"], entry["book"]
        if not book: continue
        
        bids, asks = [], []
        try:
            # Check per dati WebSocket (liste di tuple)
            if isinstance(book, dict) and "bids" in book and isinstance(book["bids"], list):
                bids, asks = book["bids"], book["asks"]
            # Fallback per REST (es. OKX)
            elif "okx" in source:
                pair_data = book.get("data", [{}])[0]
                bids, asks = pair_data.get("bids", []), pair_data.get("asks", [])
        except: continue

        # Aggregazione millimetrica per LAB
        for b in bids:
            try:
                p = math.floor(float(b[0])/config.PRICE_BUCKET_SIZE)*config.PRICE_BUCKET_SIZE
                merged_bids[p] = merged_bids.get(p, 0) + float(b[1])
            except: continue
            
        for a in asks:
            try:
                p = math.floor(float(a[0])/config.PRICE_BUCKET_SIZE)*config.PRICE_BUCKET_SIZE
                merged_asks[p] = merged_asks.get(p, 0) + float(a[1])
            except: continue

    return {"bids": merged_bids, "asks": merged_asks}
