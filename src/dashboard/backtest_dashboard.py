"""回测 Dashboard：回测结果可视化 + 交易记录查看。"""

# ---------- 标准库 ----------
import webbrowser
from threading import Timer

# ---------- 第三方库 ----------
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import dash
from dash import dcc, html, Input, Output
import dash_bootstrap_components as dbc

# ---------- 辅助函数：生成图表 ----------
def create_overview_chart(stock_code, stock_data, trades, value_history, styles=None):
    """生成综合图表（K线图 + 成交量 + 账户价值）"""
    if styles is None:
        styles = {
            'candle_up': '#D9534F',
            'candle_down': '#4C8B2F',
            'ma5': '#FF5252',
            'ma10': '#2196F3',
            'ma20': '#FF9800',
            'ma60': '#9C27B0',
            'boll_upper': '#fcbad3',
            'boll_lower': '#48466d',
            'account_value': '#2CA02C',
            'info_box': 'rgba(255, 255, 255, 0.95)',
        }

    # 确保数据包含涨跌幅
    if 'pct_change' not in stock_data.columns:
        stock_data = stock_data.copy()
        stock_data['pct_change'] = stock_data['close_price'].pct_change() * 100

    fig = make_subplots(
        rows=3, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=[0.7, 0.15, 0.15],
        subplot_titles=(
            f"股票代码 {stock_code} 价格走势与交易信号",
            "成交量",
            "账户价值",
        )
    )

    # ----- K线图 -----
    hovertexts = []
    for i in range(len(stock_data)):
        date = stock_data['date'].iloc[i].strftime('%Y-%m-%d')
        open_p = stock_data['open_price'].iloc[i]
        high_p = stock_data['high_price'].iloc[i]
        low_p = stock_data['low_price'].iloc[i]
        close_p = stock_data['close_price'].iloc[i]
        pct = stock_data['pct_change'].iloc[i] if i > 0 else np.nan
        text = f"日期: {date}<br>开盘: {open_p:.2f}<br>最高: {high_p:.2f}<br>最低: {low_p:.2f}<br>收盘: {close_p:.2f}"
        if i > 0 and not np.isnan(pct):
            color = "red" if pct > 0 else "green"
            arrow = "↑" if pct > 0 else "↓"
            text += f"<br>涨跌幅: <span style='color:{color};font-weight:bold'>{pct:.2f}% {arrow}</span>"
        hovertexts.append(text)

    fig.add_trace(
        go.Candlestick(
            x=stock_data['date'],
            open=stock_data['open_price'],
            high=stock_data['high_price'],
            low=stock_data['low_price'],
            close=stock_data['close_price'],
            name='K线',
            increasing_line_color=styles['candle_up'],
            decreasing_line_color=styles['candle_down'],
            hovertext=hovertexts,
            hoverinfo="text"
        ),
        row=1, col=1
    )

    # 移动平均线
    for ma, color in [('ma5', styles['ma5']), ('ma10', styles['ma10']),
                      ('ma20', styles['ma20']), ('ma60', styles['ma60'])]:
        if ma in stock_data.columns:
            fig.add_trace(
                go.Scatter(x=stock_data['date'], y=stock_data[ma], name=ma.upper(),
                           line=dict(color=color, width=2)),
                row=1, col=1
            )

    # 布林带
    for band, color in [('boll_upper', styles['boll_upper']), ('boll_lower', styles['boll_lower'])]:
        if band in stock_data.columns:
            fig.add_trace(
                go.Scatter(x=stock_data['date'], y=stock_data[band], name=band.upper(),
                           line=dict(color=color, width=2)),
                row=1, col=1
            )

    # 买卖点
    if trades:
        buy_date = [t['buy_date'] for t in trades]
        buy_price = [t['buy_price'] for t in trades]
        buy_hover = [f"<b>买入</b><br>{t['buy_date']}<br>价格: {t['buy_price']:.2f}<br>{t['buy_reason']}" for t in trades]
        fig.add_trace(
            go.Scatter(x=buy_date, y=buy_price, mode='markers', name='买入点',
                       marker=dict(symbol='triangle-up', size=12, color='red'),
                       hovertext=buy_hover, hoverinfo="text"),
            row=1, col=1
        )
        sell_date = [t['sell_date'] for t in trades]
        sell_price = [t['sell_price'] for t in trades]
        sell_hover = [f"<b>卖出</b><br>{t['sell_date']}<br>价格: {t['sell_price']:.2f}<br>{t['sell_reason']}" for t in trades]
        fig.add_trace(
            go.Scatter(x=sell_date, y=sell_price, mode='markers', name='卖出点',
                       marker=dict(symbol='triangle-down', size=12, color='green'),
                       hovertext=sell_hover, hoverinfo="text"),
            row=1, col=1
        )

    # 成交量
    fig.add_trace(
        go.Bar(x=stock_data.index, y=stock_data['trade_volume'], name='成交量',
               marker_color=np.where(stock_data['close_price'] >= stock_data['open_price'],
                                     styles['candle_up'], styles['candle_down'])),
        row=2, col=1
    )

    # 账户价值
    if value_history:
        value_df = pd.DataFrame(value_history).set_index('date')
        if not value_df.empty:
            value_df['pct_change'] = value_df['total_value'].pct_change() * 100
            hovertexts = []
            for i in range(len(value_df)):
                date = value_df.index[i]
                total = value_df['total_value'].iloc[i]
                pct = value_df['pct_change'].iloc[i] if i > 0 else np.nan
                text = f"日期: {date.strftime('%Y-%m-%d')}<br>账户价值: {total:,.2f}"
                if i > 0 and not np.isnan(pct):
                    color = "red" if pct > 0 else "green"
                    arrow = "↑" if pct > 0 else "↓"
                    text += f"<br>日涨跌幅: <span style='color:{color};font-weight:bold'>{pct:.2f}% {arrow}</span>"
                hovertexts.append(text)
            fig.add_trace(
                go.Scatter(x=value_df.index, y=value_df['total_value'], name='账户价值',
                           line=dict(color=styles['account_value'], width=3),
                           hovertext=hovertexts, hoverinfo="text"),
                row=3, col=1
            )

    fig.update_layout(
        title=f'股票 {stock_code} 回测策略综合分析',
        height=800,
        hovermode='x unified',
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(t=100, b=50, l=50, r=50),
        dragmode='pan'
    )
    fig.update_yaxes(title_text="价格", row=1, col=1)
    fig.update_yaxes(title_text="成交量", row=2, col=1)
    fig.update_yaxes(title_text="账户价值", row=3, col=1)
    return fig

def create_performance_summary(performance, stock_code):
    """生成绩效摘要卡片
    注意：performance 内部全是小数(0~1)，这里全部 * 100 再显示百分比。
    """
    tr = performance['total_return'] * 100
    wr = performance['win_rate'] * 100
    md = performance['max_drawdown'] * 100
    return html.Div([
        html.H4(f"股票 {stock_code} 回测绩效摘要", className="mb-3 text-center"),
        dbc.Row([
            dbc.Col(html.Div([
                html.Div("初始资金:", className="font-weight-bold"),
                html.Div(f"¥{performance['initial_capital']:,.2f}", className="text-center")
            ], className="p-2 border rounded text-center")),
            dbc.Col(html.Div([
                html.Div("最终资金:", className="font-weight-bold"),
                html.Div(f"¥{performance['final_capital']:,.2f}", className="text-center")
            ], className="p-2 border rounded text-center")),
            dbc.Col(html.Div([
                html.Div("总收益率:", className="font-weight-bold"),
                html.Div(f"{tr:.2f}%",
                         style={'color': 'red' if performance['total_return'] >= 0 else 'green'},
                         className="text-center font-weight-bold")
            ], className="p-2 border rounded text-center")),
            dbc.Col(html.Div([
                html.Div("交易次数:", className="font-weight-bold"),
                html.Div(f"{performance['trades']}", className="text-center")
            ], className="p-2 border rounded text-center")),
            dbc.Col(html.Div([
                html.Div("胜率:", className="font-weight-bold"),
                html.Div(f"{wr:.2f}%",
                         # 胜率小数：0.5 对应 50%
                         style={'color': 'red' if performance['win_rate'] >= 0.5 else 'green'},
                         className="text-center font-weight-bold")
            ], className="p-2 border rounded text-center")),
            dbc.Col(html.Div([
                html.Div("最大回撤:", className="font-weight-bold"),
                html.Div(f"{md:.2f}%",
                         style={'color': 'green'},
                         className="text-center font-weight-bold")
            ], className="p-2 border rounded text-center"))
        ])
    ])

def create_trade_details(trades):
    """生成交易明细表格
    注意：trade['price_change'] 内部是小数(0~1)，这里 * 100 再显示百分比。
    """
    if not trades:
        return html.Div("没有交易记录", className="text-center p-4", style={'color': '#666'})
    headers = ['买入日期', '买入价格', '卖出日期', '卖出价格', '盈亏比例(%)', '持仓天数', '卖出理由']
    col_widths = ['10%', '8%', '10%', '8%', '8%', '6%', '50%']
    header_row = html.Tr([
        html.Th(h, className="text-center", style={'width': w}) for h, w in zip(headers, col_widths)
    ])
    rows = []
    for i, trade in enumerate(trades):
        pc = trade['price_change'] * 100  # 小数 → 百分比显示
        profit_color = 'red' if trade['price_change'] > 0 else 'green'
        bg_color = '#f8f9fa' if i % 2 == 0 else 'white'
        rows.append(html.Tr([
            html.Td(trade['buy_date'], className="text-center", style={'backgroundColor': bg_color}),
            html.Td(f"{trade['buy_price']:.2f}", className="text-center", style={'backgroundColor': bg_color}),
            html.Td(trade['sell_date'], className="text-center", style={'backgroundColor': bg_color}),
            html.Td(f"{trade['sell_price']:.2f}", className="text-center", style={'backgroundColor': bg_color}),
            html.Td(f"{pc:.2f}%", style={'color': profit_color, 'fontWeight': 'bold',
                                                            'backgroundColor': bg_color}, className="text-center"),
            html.Td(f"{trade['position_days']}", className="text-center", style={'backgroundColor': bg_color}),
            html.Td(trade['sell_reason'], className="text-left", style={'backgroundColor': bg_color,
                                                                        'whiteSpace': 'normal', 'wordWrap': 'break-word'})
        ]))
    return html.Div([
        html.H4("交易明细", className="mt-2 mb-3 text-center text-primary"),
        html.Div(
            dbc.Table([html.Thead(header_row), html.Tbody(rows)], bordered=True, hover=True, responsive=True,
                      className="mt-3", style={'tableLayout': 'fixed', 'width': '100%'}),
            style={'maxHeight': '350px', 'overflowY': 'auto', 'border': '1px solid #dee2e6', 'borderRadius': '5px'}
        )
    ])

# ---------- Dash 应用工厂 ----------
def create_backtest_app(stock_results, all_trades, overall_performance):
    """
    创建回测结果 Dash 应用
    :param stock_results: dict，key=股票代码，value={'performance':..., 'trades':..., 'stock_data':..., 'value_history':...}
    :param all_trades: list，全部交易记录（用于可能的总览）
    :param overall_performance: dict，总体绩效
    :return: Dash app 实例
    """
    app = dash.Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])
    app.title = "股票回测分析系统"

    stock_code_list = list(stock_results.keys()) or ["无可用数据"]

    app.layout = dbc.Container(
        fluid=True,
        style={'height': '100vh', 'overflowY': 'auto', 'padding': '15px', 'backgroundColor': '#f8f9fa'},
        children=[
            dbc.Row(
                dbc.Col(
                    html.H1("股票回测策略分析系统", className="text-center mb-3 p-3 bg-primary text-white rounded"),
                    width=12
                )
            ),
            dbc.Row([
                dbc.Col([
                    html.Label("选择股票代码:", className="font-weight-bold mb-2"),
                    dcc.Dropdown(
                        id='stock-selector',
                        options=[{'label': code, 'value': code} for code in stock_code_list],
                        value=stock_code_list[0] if stock_code_list else None,
                        clearable=False,
                        className="mb-3"
                    )
                ], width=12)
            ], className="mb-3"),
            dbc.Row(
                dbc.Col(
                    html.Div(
                        dcc.Graph(id='main-chart', style={'height': '100%'},
                                  config={'scrollZoom': True, 'displayModeBar': True,
                                          'modeBarButtonsToRemove': ['lasso2d', 'select2d']}),
                        style={'overflowY': 'auto', 'maxHeight': '500px', 'border': '1px solid #ddd',
                               'borderRadius': '5px', 'padding': '10px', 'backgroundColor': 'white'}
                    ),
                    width=12
                ),
                className="mb-3"
            ),
            dbc.Row(
                dbc.Col(
                    html.Div(id='performance-summary', className="p-3 border rounded bg-white",
                             style={'height': '150px', 'overflowY': 'auto', 'overflowX': 'hidden'}),
                    width=12
                ),
                className="mb-3"
            ),
            dbc.Row(
                dbc.Col(
                    html.Div(id='trade-details', className="p-3 border rounded bg-white",
                             style={'height': '400px', 'overflowY': 'auto', 'overflowX': 'auto'}),
                    width=12
                ),
                className="mb-3"
            ),
            html.Div(style={'height': '20px'})
        ]
    )

    # ---------- 回调 ----------
    @app.callback(
        [Output('main-chart', 'figure'),
         Output('performance-summary', 'children'),
         Output('trade-details', 'children')],
        [Input('stock-selector', 'value')]
    )
    def update_charts(selected_stock):
        if not selected_stock or selected_stock not in stock_results:
            empty_fig = go.Figure()
            empty_fig.update_layout(title="请选择有效的股票代码", xaxis={"visible": False}, yaxis={"visible": False},
                                    annotations=[{"text": "没有选择股票或数据不可用", "xref": "paper", "yref": "paper",
                                                  "showarrow": False, "font": {"size": 20}}])
            return empty_fig, "请选择有效的股票代码", ""
        data = stock_results[selected_stock]
        perf = data['performance']
        trades = data['trades']
        stock_data = data['stock_data']
        value_history = data['value_history']

        fig = create_overview_chart(selected_stock, stock_data, trades, value_history)
        summary = create_performance_summary(perf, selected_stock)
        details = create_trade_details(trades)
        return fig, summary, details

    return app

def run_backtest_dashboard(stock_results, all_trades, overall_performance, port=8050):
    """启动回测 Dash 服务"""
    app = create_backtest_app(stock_results, all_trades, overall_performance)
    app.run(port=port, debug=False)
