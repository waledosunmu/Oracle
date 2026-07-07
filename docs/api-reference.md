# Polymarket API Reference

## Gamma API (Market Discovery & Metadata)

**Base URL:** `https://gamma-api.polymarket.com`  
**Auth:** None (public)  
**Rate limits:** 4,000 req/10s general; 500/10s for /events; 300/10s for /markets

### Key Endpoints

| Endpoint | Description |
|---|---|
| `GET /events` | List events with nested markets (paginated) |
| `GET /markets` | List markets directly (paginated) |
| `GET /markets/{id}` | Single market metadata |
| `GET /events/{id}` | Single event with all child markets |

**Pagination:** Use `?offset=0&limit=100` — loop until empty response.  
**Category filter:** `?tag_slug=technology` (use: `technology`, `business`, `economics`, `finance`, `fed`, `crypto`)

### Market Object Fields
```
id, question, description, category, slug, end_date, volume, liquidity,
neg_risk, tick_size, token_ids (YES/NO), resolution_source, active, closed,
archived, accepting_orders, accepting_order_timestamp, created_at, updated_at
```

---

## CLOB API (Order Book & Trading)

**Base URL:** `https://clob.polymarket.com`  
**Auth:** See levels below  
**Rate limits:** 9,000 req/10s general; 3,500 POST /order (burst); 36,000/10min sustained

### Auth Levels

```
L0 — No auth:       GET /time, GET /tick-size, GET /neg-risk
L1 — API key:       GET /book, GET /last-trade-price, GET /midpoint, GET /spread
L2 — EIP-712 sign:  POST /order, DELETE /order, GET /orders, GET /positions
```

### Key Endpoints

| Endpoint | Auth | Description |
|---|---|---|
| `GET /book?token_id={id}` | L1 | Order book snapshot |
| `GET /last-trade-price?token_id={id}` | L1 | Last trade price |
| `GET /midpoint?token_id={id}` | L1 | Mid price |
| `GET /spread?token_id={id}` | L1 | Spread |
| `POST /order` | L2 | Place order |
| `DELETE /order/{order_id}` | L2 | Cancel order |
| `GET /orders?market={id}` | L2 | Open orders |
| `GET /positions?user={addr}` | L2 | Open positions |

### Order Placement Body
```json
{
  "order": {
    "salt": <int>,
    "maker": "<address>",
    "signer": "<address>",
    "taker": "0x0000000000000000000000000000000000000000",
    "tokenId": "<token_id>",
    "makerAmount": <int_usdc_6_decimals>,
    "takerAmount": <int_shares_6_decimals>,
    "expiration": <unix_timestamp>,
    "nonce": <int>,
    "feeRateBps": <int>,
    "side": "BUY" | "SELL",
    "signatureType": 0
  },
  "signature": "<eip712_sig>",
  "orderType": "GTC" | "FOK" | "GTD"
}
```

**Tick sizes:** `0.01` for most markets; `0.001` for some. Always check `tick_size` from Gamma metadata before placing.

---

## CLOB WebSocket

**Endpoint:** `wss://ws-subscriptions-clob.polymarket.com/ws/market`

### Subscribe Message
```json
{
  "type": "subscribe",
  "markets": ["<token_id_1>", "<token_id_2>"],
  "channel": "market"
}
```

### Event Types
- `price_change`: `{asset_id, price, size, side, timestamp}`
- `book`: full order book snapshot
- `tick_size_change`: market tick size updated
- `last_trade_price`: `{asset_id, price}`

**Max parallel connections:** 6 (Polymarket recommended)  
**Reconnection:** Exponential backoff — 1s, 2s, 4s, 8s, 16s, 30s (cap)

---

## Data API (Positions, Trades, PnL)

**Base URL:** `https://data-api.polymarket.com`  
**Auth:** L2 API key  
**Rate limits:** 1,000 req/10s general; 200/10s for /trades; 150/10s for /positions

| Endpoint | Description |
|---|---|
| `GET /positions?user={addr}` | All open positions for a wallet |
| `GET /trades?user={addr}` | Trade history for a wallet |
| `GET /profiles?address={addr}` | Wallet profile + stats |
| `GET /leaderboard` | Top wallets by PnL |

---

## Polygon RPC

**Chain ID:** 137  
**Free RPC providers:** Alchemy, Infura (~300K calls/month free tier)

**Key events to monitor:**
- USDC transfers (ERC-20 Transfer on USDC contract)
- CTF token transfers (ERC-1155 TransferSingle on CTF contract)
- Polymarket CLOB exchange contract events

**CTF contract:** `0x4D97DCd97eC945f40cF65F87097ACe5EA0476045` (Polygon)  
**USDC contract:** `0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174` (Polygon USDC)

---

## py-clob-client Auth Setup

```python
from py_clob_client.client import ClobClient
from py_clob_client.constants import POLYGON

client = ClobClient(
    host="https://clob.polymarket.com",
    key=PRIVATE_KEY,           # wallet private key
    chain_id=POLYGON,          # 137
)

# Derive or create API credentials (L2)
creds = client.create_or_derive_api_creds()
client.set_api_creds(creds)

# Now L1 and L2 calls available
order_book = client.get_order_book(token_id)
```
