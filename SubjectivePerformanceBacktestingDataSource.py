import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from subjective_abstract_data_source_package import SubjectiveDataSource

from trading_contracts.plugin_support import icon_for


class SubjectivePerformanceBacktestingDataSource(SubjectiveDataSource):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    @classmethod
    def connection_schema(cls):
        return {"starting_cash": {"type": "number", "label": "Starting Cash", "default": 1000}, "fee_pct": {"type": "number", "label": "Fee Percent", "default": 0}}

    @classmethod
    def request_schema(cls):
        return {"klines": {"type": "array", "label": "Klines", "required": True}, "orders": {"type": "array", "label": "Orders", "required": True}}

    @classmethod
    def output_schema(cls):
        return {"pnl": {"type": "number", "label": "PnL"}, "realized_pnl": {"type": "number", "label": "Realized PnL"}, "ending_cash": {"type": "number", "label": "Ending Cash"}, "positions": {"type": "object", "label": "Positions"}, "trades": {"type": "array", "label": "Trades"}, "error": {"type": "text", "label": "Error"}}

    @classmethod
    def icon(cls):
        return icon_for(__file__)

    def run(self, request):
        request = request or {}
        try:
            candles = request.get("klines") or []
            price_by_symbol_time = {
                (str(item.get("symbol", "")).upper(), int(item.get("open_time", index))): Decimal(str(item.get("close", item.get("last", 0))))
                for index, item in enumerate(candles)
            }
            latest_by_symbol = {}
            for item in candles:
                latest_by_symbol[str(item.get("symbol", "")).upper()] = Decimal(str(item.get("close", item.get("last", 0))))
            cash = Decimal(str(request.get("starting_cash", self._connection.get("starting_cash", 1000))))
            fee_pct = Decimal(str(request.get("fee_pct", self._connection.get("fee_pct", 0))))
            positions, cost, trades = {}, {}, []
            realized = Decimal("0")
            for index, order in enumerate(request.get("orders") or []):
                symbol = str(order["symbol"]).upper()
                order_time = int(order.get("open_time", index))
                price = Decimal(str(order.get("price") or price_by_symbol_time.get((symbol, order_time)) or latest_by_symbol.get(symbol, 0)))
                if price <= 0:
                    raise ValueError(f"price unavailable for {symbol}")
                qty = Decimal(str(order.get("qty") or (Decimal(str(order.get("quote_amt", 0))) / price)))
                fee = qty * price * fee_pct / Decimal("100")
                if order["side"].upper() == "BUY":
                    cash -= qty * price + fee
                    positions[symbol] = positions.get(symbol, Decimal("0")) + qty
                    cost[symbol] = cost.get(symbol, Decimal("0")) + qty * price + fee
                else:
                    held = positions.get(symbol, Decimal("0"))
                    sold = min(qty, held)
                    average_cost = cost.get(symbol, Decimal("0")) / held if held else Decimal("0")
                    proceeds = sold * price
                    sell_fee = sold * price * fee_pct / Decimal("100")
                    cash += proceeds - sell_fee
                    realized += proceeds - sell_fee - sold * average_cost
                    positions[symbol] = held - sold
                    cost[symbol] = cost.get(symbol, Decimal("0")) - sold * average_cost
                trade_fee = fee if order["side"].upper() == "BUY" else sold * price * fee_pct / Decimal("100")
                trades.append({"symbol": symbol, "side": order["side"].upper(), "qty": str(qty), "price": str(price), "fee": str(trade_fee)})
            equity = cash + sum(qty * latest_by_symbol.get(symbol, Decimal("0")) for symbol, qty in positions.items())
            starting = Decimal(str(request.get("starting_cash", self._connection.get("starting_cash", 1000))))
            return {"pnl": float(equity - starting), "realized_pnl": float(realized), "ending_cash": float(cash), "positions": {key: str(value) for key, value in positions.items()}, "trades": trades, "error": ""}
        except Exception as exc:
            return {"pnl": 0.0, "realized_pnl": 0.0, "ending_cash": 0.0, "positions": {}, "trades": [], "error": str(exc)}
