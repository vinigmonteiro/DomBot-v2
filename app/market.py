    return _frame(rows).tail(limit).reset_index(drop=True)

def _hyperliquid_candles(interval="15m", limit=250):
    end = int(datetime.now(timezone.utc).timestamp() * 1000)
    start = end - limit * 15 * 60 * 1000
    payload = {"type": "candleSnapshot",
               "req": {"coin": "HYPE", "interval": interval,
                       "startTime": start, "endTime": end}}
    r = requests.post(HYPERLIQUID, json=payload, headers=HEADERS, timeout=20)
    r.raise_for_status()
    raw = r.json()
    rows = [[int(x["t"] / 1000), x["o"], x["h"], x["l"], x["c"], x["v"]]
            for x in raw]
    return _frame(rows).tail(limit).reset_index(drop=True)

def candles(asset, interval="15m", limit=250):
    if asset in ("SOL", "BTC"):
        # Binance can return HTTP 451 from some hosting regions/IP ranges.
        # Use Coinbase public USD spot candles instead; no API key required.
        return _coinbase_candles(asset, interval, limit)
    if asset == "HYPE":
        return _hyperliquid_candles(interval, limit)
    raise ValueError(f"Ativo não suportado: {asset}")

def prices():
    # Fetch independently so the error identifies the affected asset.
    result = {}
    errors = []
    for asset in ("SOL", "HYPE", "BTC"):
        try:
            result[asset] = float(candles(asset, limit=3).iloc[-1]["close"])
        except Exception as exc:
            errors.append(f"{asset}: {type(exc).__name__}: {exc}")
    if errors:
        raise RuntimeError("Falha ao obter preços: " + " | ".join(errors))
    return result
