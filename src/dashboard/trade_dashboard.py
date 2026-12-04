"""实盘交易 Dashboard：实时持仓/盈亏监控 + 交易日志查看。"""

# ---------- 标准库 ----------
from datetime import datetime

# ---------- 第三方库 ----------
import dash
from dash import dcc, html, dash_table, Input, Output
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.storage import read_runtime_csv
from src.data.internal_contracts import ACCOUNT_SCHEMA, CHOSEN_STOCK_SCHEMA, POSITION_SCHEMA, TRADE_LOG_SCHEMA
from src.strategies import get_trading_strategy_names
from src.utils.paths import RUNTIME_ACCOUNT_DATA_CSV, RUNTIME_CHOSEN_STOCK_CSV, RUNTIME_POSITION_DATA_CSV, RUNTIME_TRADE_LOG_CSV

# ---------- 辅助函数 ----------
def get_account_cards():
    try:
        df = read_runtime_csv(RUNTIME_ACCOUNT_DATA_CSV, dtype=ACCOUNT_SCHEMA)
    except:
        return dbc.Col(html.P("暂无账户数据", className="text-muted"), width=12)
    if df.empty:
        return dbc.Col(html.P("暂无账户数据", className="text-muted"), width=12)
    cards = []
    for _, row in df.iterrows():
        acc = row["账户类型"]
        total = row["总资产"]
        color = "success" if total > 100000 else "primary"
        cards.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody([
                        html.H5(acc, className="card-title"),
                        html.H6(f"总资产: ¥{total:,.2f}", className=f"text-{color}"),
                        html.P(f"可用余额: ¥{row['可用余额']:,.2f}", className="card-text text-muted"),
                    ]),
                    className="shadow-sm h-100 border-left border-4 border-primary",
                    style={"borderLeftColor": "#667eea"}
                ),
                md=3, sm=6, className="mb-3"
            )
        )
    return cards

def get_scheme_bar_figure():
    try:
        df = read_runtime_csv(RUNTIME_CHOSEN_STOCK_CSV, dtype=CHOSEN_STOCK_SCHEMA)
    except:
        df = pd.DataFrame()
    if df.empty:
        fig = go.Figure()
        fig.update_layout(title="暂无数据", annotations=[{"text": "尚未检测到任何策略", "xref": "paper", "yref": "paper", "showarrow": False}])
        return fig
    # 从注册表获取所有实盘策略名称
    all_strategy_names = get_trading_strategy_names()
    # 统计 CSV 中各策略的数量（列名现在是"策略名称"）
    counts = df['策略名称'].value_counts().to_dict()
    strategy_names = all_strategy_names
    strategy_counts = [counts.get(name, 0) for name in strategy_names]
    colors = ['#d3d3d3' if v == 0 else '#1f77b4' for v in strategy_counts]
    fig = go.Figure(data=[go.Bar(
        x=strategy_names,
        y=strategy_counts,
        marker_color=colors,
        text=strategy_counts,
        textposition='outside'
    )])
    fig.update_layout(
        showlegend=False,
        margin=dict(l=20, r=20, t=30, b=20),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)"
    )
    return fig

def get_stock_table_data():
    try:
        df = read_runtime_csv(RUNTIME_CHOSEN_STOCK_CSV, dtype=CHOSEN_STOCK_SCHEMA)
        return df.to_dict('records')
    except:
        return []

def get_position_data():
    try:
        df = read_runtime_csv(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
        df = df[df["今日卖出状态"] == 0]
        return df.to_dict('records')
    except:
        return []

def get_trade_log_today():
    try:
        df = read_runtime_csv(RUNTIME_TRADE_LOG_CSV, dtype=TRADE_LOG_SCHEMA)
        today = datetime.now().strftime("%Y-%m-%d")
        df = df[df["交易日期"] == today]
        return df.to_dict('records')
    except:
        return []

# ---------- Dash 应用工厂 ----------
def create_trade_app():
    app = dash.Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP])
    app.title = "股票交易监控系统"

    app.layout = dbc.Container(
        fluid=True,
        style={"padding": "20px", "backgroundColor": "#f8f9fa"},
        children=[
            dbc.Row([
                dbc.Col(
                    html.H1(
                        "🤖 股票交易监控系统",
                        className="text-center text-white p-3 rounded",
                        style={"background": "linear-gradient(135deg, #667eea 0%, #764ba2 100%)"}
                    ),
                    width=12
                )
            ], className="mb-4"),
            dbc.Row([
                dbc.Col([
                    html.Label("刷新频率:", className="mr-2 font-weight-bold"),
                    dcc.Dropdown(
                        id="refresh-rate",
                        options=[
                            {"label": "1秒", "value": 1000},
                            {"label": "5秒", "value": 5000},
                            {"label": "10秒", "value": 10000}
                        ],
                        value=1000,
                        clearable=False,
                        style={"width": "150px", "display": "inline-block"}
                    )
                ], md=3, className="d-flex align-items-center"),
                dbc.Col(
                    html.Div(id="status-bar", className="alert alert-info", children="状态：加载中..."),
                    md=9
                )
            ], className="mb-3"),
            dbc.Tabs([
                dbc.Tab(label="📊 概况", children=[
                    dbc.Row(id="account-cards", className="mb-3"),
                    dbc.Row([
                        dbc.Col(
                            dbc.Card([
                                dbc.CardHeader("📈 各方案股票数量", className="font-weight-bold"),
                                dbc.CardBody(dcc.Graph(id="scheme-bar", config={"displayModeBar": False}))
                            ], className="shadow-sm"),
                            width=12
                        )
                    ], className="mb-3"),
                    dbc.Row([
                        dbc.Col(
                            dbc.Card([
                                dbc.CardHeader("📋 检测到的股票（符合方案）", className="font-weight-bold"),
                                dbc.CardBody(
                                    dash_table.DataTable(
                                        id="stock-table",
                                        columns=[
                                            {"name": "代码", "id": "股票代码"},
                                            {"name": "名称", "id": "股票名称"},
                                            {"name": "策略名称", "id": "策略名称"}
                                        ],
                                        style_cell={'textAlign': 'center', 'fontSize': 14},
                                        style_header={'fontWeight': 'bold', 'backgroundColor': '#e9ecef'},
                                        style_table={'overflowX': 'auto', 'maxHeight': '400px', 'overflowY': 'auto'},
                                        page_size=20,
                                        sort_action='native',
                                        filter_action='native'
                                    )
                                )
                            ], className="shadow-sm"),
                            width=12
                        )
                    ])
                ]),
                dbc.Tab(label="📦 当前持仓", children=[
                    dbc.Row([
                        dbc.Col(
                            dbc.Card([
                                dbc.CardHeader("📦 当前持仓明细", className="font-weight-bold"),
                                dbc.CardBody(
                                    dash_table.DataTable(
                                        id="position-table",
                                        columns=[
                                            {"name": "股票代码", "id": "股票代码"},
                                            {"name": "股票名称", "id": "股票名称"},
                                            {"name": "账户类型", "id": "账户类型"},
                                            {"name": "方案名称", "id": "方案名称"},
                                            {"name": "买入日期", "id": "买入日期"},
                                            {"name": "买入价格", "id": "买入价格"},
                                            {"name": "买入数量", "id": "买入数量"},
                                            {"name": "持仓天数", "id": "持仓天数"},
                                            {"name": "今日买入", "id": "今日买入状态"},
                                            {"name": "今日卖出", "id": "今日卖出状态"},
                                        ],
                                        style_cell={'textAlign': 'center', 'fontSize': 13},
                                        style_header={'fontWeight': 'bold', 'backgroundColor': '#e9ecef'},
                                        style_table={'overflowX': 'auto', 'maxHeight': '500px', 'overflowY': 'auto'},
                                        page_size=30,
                                        sort_action='native',
                                        filter_action='native'
                                    )
                                )
                            ], className="shadow-sm"),
                            width=12
                        )
                    ])
                ]),
                dbc.Tab(label="📝 今日交易", children=[
                    dbc.Row([
                        dbc.Col(
                            dbc.Card([
                                dbc.CardHeader("📝 今日交易记录", className="font-weight-bold"),
                                dbc.CardBody(
                                    dash_table.DataTable(
                                        id="trade-log-table",
                                        columns=[
                                            {"name": "股票代码", "id": "股票代码"},
                                            {"name": "股票名称", "id": "股票名称"},
                                            {"name": "账户类型", "id": "账户类型"},
                                            {"name": "方案名称", "id": "方案名称"},
                                            {"name": "交易类型", "id": "交易类型"},
                                            {"name": "交易日期", "id": "交易日期"},
                                            {"name": "交易时间", "id": "交易时间"},
                                            {"name": "交易价格", "id": "交易价格"},
                                            {"name": "交易数量", "id": "交易数量"},
                                            {"name": "交易理由", "id": "交易理由"},
                                        ],
                                        style_cell={'textAlign': 'center', 'fontSize': 13},
                                        style_header={'fontWeight': 'bold', 'backgroundColor': '#e9ecef'},
                                        style_table={'overflowX': 'auto', 'maxHeight': '500px', 'overflowY': 'auto'},
                                        page_size=30,
                                        sort_action='native',
                                        filter_action='native'
                                    )
                                )
                            ], className="shadow-sm"),
                            width=12
                        )
                    ])
                ])
            ]),
            dcc.Interval(id="interval-component", interval=1000)
        ]
    )

    @app.callback(
        [Output("status-bar", "children"),
         Output("status-bar", "className")],
        [Input("interval-component", "n_intervals")]
    )
    def update_status(n):
        current_time = datetime.now().strftime("%H:%M:%S")
        return f"状态：运行中  最后更新: {current_time}", "alert alert-info"

    @app.callback(
        Output("account-cards", "children"),
        [Input("interval-component", "n_intervals")]
    )
    def update_account_cards(n):
        return get_account_cards()

    @app.callback(
        Output("scheme-bar", "figure"),
        [Input("interval-component", "n_intervals")]
    )
    def update_scheme_bar(n):
        return get_scheme_bar_figure()

    @app.callback(
        Output("stock-table", "data"),
        [Input("interval-component", "n_intervals")]
    )
    def update_stock_table(n):
        return get_stock_table_data()

    @app.callback(
        Output("position-table", "data"),
        [Input("interval-component", "n_intervals")]
    )
    def update_positions(n):
        return get_position_data()

    @app.callback(
        Output("trade-log-table", "data"),
        [Input("interval-component", "n_intervals")]
    )
    def update_trade_log(n):
        return get_trade_log_today()

    @app.callback(
        Output("interval-component", "interval"),
        [Input("refresh-rate", "value")]
    )
    def set_interval(value):
        return value if value else 1000

    return app

def run_trade_dashboard(port=5000):
    import logging
    log = logging.getLogger('werkzeug')
    log.setLevel(logging.ERROR)
    app = create_trade_app()
    app.run(host='0.0.0.0', port=port, debug=False, threaded=True)
