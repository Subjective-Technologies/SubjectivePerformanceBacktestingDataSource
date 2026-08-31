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
        return {"pnl": {"type": "number", "label": "PnL"}, "realized_pnl": {"type": "number", "label": "Realized PnL"}, "ending_cash": {"type": "number", "label": "Ending Cash"}, "positions": {"type": "object", "label": "Positions"}, "trades": {"type": "array", "label": "Trades"}, "orders": {"type": "array", "label": "Evaluated Orders"}, "channel_stats": {"type": "object", "label": "Channel Statistics"}, "best_channels": {"type": "array", "label": "Best Channels"}, "error": {"type": "text", "label": "Error"}}

    @classmethod
    def icon(cls):
        return icon_for(__file__)

    def run(self, request):
        request = request or {}
        evaluated_orders = list(request.get("orders") or [])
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
            for index, order in enumerate(evaluated_orders):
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
                latest = latest_by_symbol.get(symbol, price)
                mark_pnl = qty * (latest - price) - trade_fee if order["side"].upper() == "BUY" else qty * (price - latest) - trade_fee
                trades.append({"symbol": symbol, "side": order["side"].upper(), "qty": str(qty), "price": str(price), "fee": str(trade_fee), "mark_pnl": float(mark_pnl), "order_id": str(order.get("order_id", "")), "reason": str(order.get("reason", "")), "sources": list(order.get("sources") or [])})
            equity = cash + sum(qty * latest_by_symbol.get(symbol, Decimal("0")) for symbol, qty in positions.items())
            starting = Decimal(str(request.get("starting_cash", self._connection.get("starting_cash", 1000))))
            channel_stats = {}
            for trade in trades:
                for source in trade["sources"]:
                    if not str(source).startswith("telegram:"):
                        continue
                    channel = str(source).split(":", 1)[1]
                    stats = channel_stats.setdefault(channel, {"orders": 0, "wins": 0, "losses": 0, "pnl": 0.0, "success_rate": 0.0})
                    stats["orders"] += 1
                    stats["pnl"] += trade["mark_pnl"]
                    stats["wins" if trade["mark_pnl"] > 0 else "losses"] += 1
            for stats in channel_stats.values():
                stats["pnl"] = round(stats["pnl"], 8)
                stats["success_rate"] = round(stats["wins"] / stats["orders"], 8) if stats["orders"] else 0.0
            best_channels = [channel for channel, stats in sorted(channel_stats.items(), key=lambda item: (-item[1]["pnl"], item[0])) if stats["pnl"] > 0]
            return {"pnl": float(equity - starting), "realized_pnl": float(realized), "ending_cash": float(cash), "positions": {key: str(value) for key, value in positions.items()}, "trades": trades, "orders": evaluated_orders, "channel_stats": channel_stats, "best_channels": best_channels, "error": ""}
        except Exception as exc:
            return {"pnl": 0.0, "realized_pnl": 0.0, "ending_cash": 0.0, "positions": {}, "trades": [], "orders": evaluated_orders, "channel_stats": {}, "best_channels": [], "error": str(exc)}
