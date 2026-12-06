# ---------- 标准库 ----------
import logging
from datetime import datetime

# ---------- 第三方库 ----------
import akshare as ak
import pandas as pd

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class
from src.core.field_def import FieldDef

logger = logging.getLogger(__name__)
STRATEGY_NAME = "隔夜盘"

CLIENT_RULES = """
【隔夜盘】

【实盘】
买入条件（全部满足）：
1）当日涨幅 2%~5%
2）当日振幅 3%~6%
3）连续上涨 1~3 天
4）近 10 个交易日内有过涨停
5）n-1日 RSI1 < RSI3，n日 RSI1 > RSI3（RSI1上穿RSI3）
6）P买=P收（收盘价）
7）14:30 后买入
8）10:00 后实时价格始终高于实时均价线

卖出条件（满足任一）：
- 化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
- 引擎层通用卖出保护（按执行顺序，禁止绕过）：
  ① 一字板不卖（最高优先级，拒绝一切卖出）
- 已禁用的引擎层规则：自动止盈（用户要求暂时禁用）
- 策略原有卖出（次日9:55~10:05锁盈 / 10:30强平等）已全部停用

【回测】
买入条件（全部满足）：
1）当日涨幅 2%~5%
2）当日振幅 3%~6%
3）连续上涨 1~3 天
4）近 10 个交易日内有过涨停
5）n-1日 RSI1 < RSI3，n日 RSI1 > RSI3（RSI1上穿RSI3）
6）P买=P收（收盘价）
7）无分时数据，实盘条件 7 跳过

卖出条件（满足任一）：
- 化境卖出（日线近似）：KDJ J<K 且 LWR L1>L2 → 以P收卖出
- 引擎层通用卖出保护：一字板不卖继续生效
- 已禁用的引擎层规则：自动止盈（用户要求暂时禁用）
- 策略原有卖出已全部停用
"""

@register_strategy_class
class GeYePanStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["信达证券账户A", "信达证券账户B", "南京证券账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('pct_change', '当日涨幅%', 10, '0.00'),
        FieldDef('amplitude',  '当日振幅%', 10, '0.00'),
        FieldDef('consecutive_up', '连涨天数', 10),
        FieldDef('rsi1_cur',   'n日RSI1', 10, '0.0'),
        FieldDef('rsi3_cur',   'n日RSI3', 10, '0.0'),
    ]

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        if i < 10:
            return None
        pct_change = (ind.close_price[i] - ind.close_price[i - 1]) / ind.close_price[i - 1] * 100
        amplitude = (ind.high_price[i] - ind.low_price[i]) / ind.close_price[i - 1] * 100
        consecutive_up = 0
        j = i
        while j > 0 and ind.close_price[j] > ind.close_price[j - 1]:
            consecutive_up += 1
            j -= 1
        has_limit_up = False
        limit_day_str = None
        if i >= 10:
            for k in range(i - 10, i):
                if k > 0 and (ind.close_price[k] / ind.close_price[k - 1] - 1) >= 0.095:
                    has_limit_up = True
                    try:
                        d = ind.date[k]
                        if hasattr(d, 'strftime'):
                            limit_day_str = d.strftime('%Y-%m-%d')
                        else:
                            limit_day_str = str(d)
                    except Exception:
                        pass
                    break
        if not (2.0 <= pct_change <= 5.0):
            return None
        if not (3.0 <= amplitude <= 6.0):
            return None
        if not (1 <= consecutive_up <= 3):
            return None
        if not has_limit_up:
            return None
        try:
            rsi1_cur = ind.rsi1[i]
            rsi3_cur = ind.rsi3[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi3_prev = ind.rsi3[i - 1]
            if None in (rsi1_cur, rsi3_cur, rsi1_prev, rsi3_prev):
                return None
            if not (rsi1_cur > rsi3_cur and rsi1_prev < rsi3_prev):
                return None
        except Exception:
            return None
        return {
            'buy_price': ind.close_price[i],
            'pct_change': round(pct_change, 2),
            'amplitude': round(amplitude, 2),
            'consecutive_up': consecutive_up,
            'has_limit_up': has_limit_up,
            'limit_day_str': limit_day_str,
            'rsi1_cur': rsi1_cur,
            'rsi3_cur': rsi3_cur,
            'rsi1_prev': rsi1_prev,
            'rsi3_prev': rsi3_prev,
        }

    def should_buy(self, ind, i, signal, current_time):
        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        if not stock_code:
            return False, "数据缺失: 股票代码"
        hour, minute = current_time.hour, current_time.minute
        if not (hour == 14 and minute >= 30):
            return False, f"未到买入时间: 当前{hour}:{minute:02d} < 要求14:30"
        pct_change = signal.get('pct_change', 0)
        amplitude = signal.get('amplitude', 0)
        consecutive_up = signal.get('consecutive_up', 0)
        has_limit_up = signal.get('has_limit_up', False)
        limit_day_str = signal.get('limit_day_str')
        rsi1_cur = signal.get('rsi1_cur')
        rsi3_cur = signal.get('rsi3_cur')
        rsi1_prev = signal.get('rsi1_prev')
        rsi3_prev = signal.get('rsi3_prev')
        target_price = signal.get('buy_price')
        cur_price = ind.close_price[i]
        try:
            today_str = datetime.now().strftime('%Y-%m-%d')
            start_dt = f'{today_str} 09:30:00'
            end_dt = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            min_df = ak.stock_zh_a_hist_min_em(symbol=stock_code, start_date=start_dt, end_date=end_dt, period='1', adjust='qfq')
            if min_df is None or min_df.empty:
                return False, "数据缺失: 分钟行情"
            min_df = min_df.sort_values('时间')
            min_df['cum_avg_price'] = (min_df['成交额'].cumsum() / (min_df['成交量'].cumsum() * 100)).round(2)
            min_df['time'] = pd.to_datetime(min_df['时间'])
            start_time = pd.Timestamp(f'{today_str} 10:00:00')
            valid_df = min_df[min_df['time'] >= start_time]
            if len(valid_df) == 0:
                return False, "分钟行情: 10:00后无可用数据"
            all_above = (valid_df['收盘'] >= valid_df['cum_avg_price']).all()
            if all_above:
                reason_parts = ["【隔夜盘买入】"]
                reason_parts.append(f"涨幅={pct_change:.2f}% ∈ [2%,5%]")
                reason_parts.append(f"振幅={amplitude:.2f}% ∈ [3%,6%]")
                reason_parts.append(f"连涨{consecutive_up}天 ∈ [1,3]")
                if has_limit_up:
                    if limit_day_str:
                        reason_parts.append(f"近10日涨停日={limit_day_str}")
                    else:
                        reason_parts.append("近10日有涨停")
                if rsi1_prev is not None and rsi3_prev is not None and rsi1_cur is not None and rsi3_cur is not None:
                    reason_parts.append(
                        f"RSI1上穿RSI3: n-1日RSI1={rsi1_prev:.1f}<RSI3={rsi3_prev:.1f}；"
                        f"n日RSI1={rsi1_cur:.1f}>RSI3={rsi3_cur:.1f}"
                    )
                if target_price is not None:
                    reason_parts.append(f"P买=收盘价={target_price:.2f}")
                reason_parts.append(f"买入时间={hour}:{minute:02d}≥14:30")
                reason_parts.append("10:00后实时价格始终高于均价线")
                if cur_price is not None:
                    reason_parts.append(f"现价={cur_price:.2f}")
                return True, "；".join(reason_parts)
        except Exception as e:
            return False, f"分钟行情: 异常{type(e).__name__}"
        return False, "实时验证: 10:00后价格未始终高于均价线"

    def should_sell(self, ind, i, position, current_time):
        return None

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 10:
            return False, None, None, {}
        pct_change = (ind.close_price[i] - ind.close_price[i - 1]) / ind.close_price[i - 1] * 100
        amplitude = (ind.high_price[i] - ind.low_price[i]) / ind.close_price[i - 1] * 100
        consecutive_up = 0
        j = i
        while j > 0 and ind.close_price[j] > ind.close_price[j - 1]:
            consecutive_up += 1
            j -= 1
        has_limit_up = False
        if i >= 10:
            for k in range(i - 10, i):
                if k > 0 and (ind.close_price[k] / ind.close_price[k - 1] - 1) >= 0.095:
                    has_limit_up = True
                    break
        if not (2.0 <= pct_change <= 5.0):
            return False, None, None, {}
        if not (3.0 <= amplitude <= 6.0):
            return False, None, None, {}
        if not (1 <= consecutive_up <= 3):
            return False, None, None, {}
        if not has_limit_up:
            return False, None, None, {}
        try:
            rsi1_cur = ind.rsi1[i]
            rsi3_cur = ind.rsi3[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi3_prev = ind.rsi3[i - 1]
            if None in (rsi1_cur, rsi3_cur, rsi1_prev, rsi3_prev):
                return False, None, None, {}
            if not (rsi1_cur > rsi3_cur and rsi1_prev < rsi3_prev):
                return False, None, None, {}
        except Exception:
            return False, None, None, {}
        buy_reason = "P买=收盘价"
        return True, ind.close_price[i], buy_reason, {
            'pct_change': pct_change,
            'amplitude': amplitude,
            'consecutive_up': consecutive_up,
            'rsi1_cur': rsi1_cur,
            'rsi3_cur': rsi3_cur,
        }

    def sell_signal(self, ind, i, current_trade):
        return False, None, None
