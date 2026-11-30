"""Reporting for A-grade setups. Trade execution remains in a_grade_backtest."""

from math import fsum


def open_trade_valuation(trade, mark_price, multiplier, cost):
    """Split a partially closed trade without charging the round-trip cost twice."""
    remaining = trade['rem_weight']
    side = 1 if trade['direction'] == 'LONG' else -1
    cost_points = cost / multiplier
    partial_points = trade['locked_pts'] - (1 - remaining) * cost_points
    remaining_points = remaining * ((mark_price - trade['entry_price']) * side - cost_points)

    def measure(points):
        return {'points': round(points, 2), 'r': round(points / trade['risk_pts'], 2),
                'pnl_per_lot': round(points * multiplier, 2)}

    return {'remaining_fraction': remaining, 'partial_realized': measure(partial_points),
            'remaining_unrealized': measure(remaining_points), 'marked_total': measure(partial_points + remaining_points)}


def build_a_grade_report(trades, multiplier):
    """Calculate closed-trade statistics without discarding open trades in the ledger."""
    internal = {'cur_stop', 'locked_pts', 'rem_weight'}
    ledger = [{key: value for key, value in trade.items() if key not in internal} for trade in trades]
    closed = sorted((trade for trade in ledger if trade['reason'] != 'OPEN'), key=lambda trade: trade['exit_time'])
    open_count = len(ledger) - len(closed)
    cumulative = perfect = peak = max_drawdown = 0.0
    curve = []
    for trade in closed:
        cumulative = round(cumulative + trade['r_mult'], 2)
        if trade['score'] == 6:
            perfect = round(perfect + trade['r_mult'], 2)
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, round(peak - cumulative, 2))
        trade.update(cum_r=cumulative, cum_r_6of6=perfect)
        curve.append({'id': trade['id'], 'date': trade['exit_time'], 'score': trade['score'],
                      'r_mult': trade['r_mult'], 'cum_r': cumulative, 'cum_r_6of6': perfect})

    all_r = [trade['r_mult'] for trade in closed]
    wins = sum(value > 0.2 for value in all_r)
    losses = sum(value < -0.2 for value in all_r)
    breakevens = len(closed) - wins - losses
    gross_win = fsum(value for value in all_r if value > 0)
    gross_loss = -fsum(value for value in all_r if value < 0)
    avg_risk = fsum(trade['risk_pts'] for trade in closed) / len(closed) if closed else None

    summary = {
        'total_trades': len(ledger), 'closed_trades': len(closed), 'open_trades': open_count,
        'count_6of6': sum(trade['score'] == 6 for trade in ledger),
        'count_5of6': sum(trade['score'] == 5 for trade in ledger),
        'wins': wins, 'losses': losses, 'breakevens': breakevens,
        'win_rate_pct': round(100 * wins / len(closed), 1) if closed else None,
        'non_loss_rate_pct': round(100 * (wins + breakevens) / len(closed), 1) if closed else None,
        'net_r': cumulative, 'net_r_6of6': perfect,
        'net_r_5of6': round(fsum(trade['r_mult'] for trade in closed if trade['score'] == 5), 2),
        'net_pts': round(fsum(trade['pnl_pts'] for trade in closed), 2),
        'net_pnl_per_lot': round(fsum(trade['pnl_per_lot'] for trade in closed), 2),
        # Preserve the API's signed drawdown value; the page shows its magnitude.
        'max_drawdown_r': -max_drawdown if max_drawdown else 0.0,
        'profit_factor': round(gross_win / gross_loss, 2) if gross_loss else None,
        'avg_1r_pts': round(avg_risk, 2) if avg_risk is not None else None,
        'avg_1r_per_lot': round(avg_risk * multiplier, 2) if avg_risk is not None else None,
    }
    return {'report_version': 2, 'summary': summary, 'equity_curve': curve, 'trades': ledger}
