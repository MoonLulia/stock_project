---
description: 通达信 GUI 自动化铁律：pyautogui 鼠标遮挡、locate 函数选择、进程启动/杀进程、DPI 缩放、三层启动策略
alwaysApply: false
globs: "src/live/gui_automation.py"
---

# GUI 自动化铁律

`src/live/gui_automation.py` 通达信 GUI 自动化层经多轮重构，以下是踩过的坑和必须遵守的规则。**修改 GUI 自动化相关代码前必须读完本节**。

## 1. pyautogui click 后鼠标必然遮挡（高频坑）

**凡是点完 A → 立刻要用 `locateOnScreen` 在 A 附近（下拉列表、重试同一按钮、任务栏刚点开的窗口）找东西**，必须 `pg.moveTo(box.left - offset, ...)` 把鼠标移开。`locateOnScreen` 是像素匹配，鼠标光标本身就是一个像素色块，会让匹配失败。

**典型场景**：
- 点 `select_account.png` → 下拉列表在按钮正下方 → 鼠标不移开，`locateOnScreen` 找 `account_xxx.png` 每次都失败
- 点 `ths_icon.png` → 任务栏图标 → 鼠标不移开，重试时永远找不到自己刚点过的图标
- 点 `order_btn.png` → 交易界面弹出 → 鼠标不移开，重试时可能挡住交易界面标志

## 2. `locateCenterOnScreen` vs `locateOnScreen` 的选择

| 函数 | 返回类型 | 可用属性 |
|---|---|---|
| `locateCenterOnScreen` | `Point(x, y)` | 只有 `.x` `.y`，**没有** `.left` `.top` `.height` |
| `locateOnScreen` | `Box(left, top, right, bottom)` | 四个边 `.left` `.top` `.right` `.bottom`，还有 `.width` `.height` |

**要算鼠标偏移 = 必须用 `locateOnScreen`**。混用会导致 `AttributeError: 'Point' object has no attribute 'left'`。

**分工原则**：只需要点中心 → `locateCenterOnScreen`；需要 `.left`/`.top`/`.height` 算偏移（鼠标移开）→ `locateOnScreen`。

## 3. 通达信交易端不能直接 start 子进程

**`xiadan.exe` 不能用 `Application.start(xiadan.exe)` 直接启动**——那样绕过了同花顺主程序的账号管理，会丢账户配置数据（重新启动后通达信无法自动登录，卡在登录对话框）。

**正确启动方式**（从同花顺主程序间接进入）：
```
点任务栏 ths_icon.png → 启动/激活同花顺主程序
等 order_button.png 出现（主程序登录完成，最多 30s）
connect hexin.exe → set_focus + maximize（确保主窗口在最前可见）
点 order_button.png → 进入交易界面
等 login_account.png 出现（交易界面就绪，最多 30s）
```

## 4. 杀进程后必须等它真的退干净

`taskkill /F /IM xiadan.exe` 返回 exit code 0 不代表进程已退出。必须轮询 `tasklist` 确认进程真正消失，再拉起新实例——不然写账户配置文件时会冲突导致数据损坏。

当前实现：`_kill_xiadan()` 用 `tasklist | find "xiadan.exe"` 轮询，每次间隔 2s，最多 20s。

## 5. pywinauto connect 用进程名即可，不需要完整路径

之前存 `THS_EXE_PATH = r"C:\同花顺软件\同花顺\xiadan.exe"` 是冗余的。`connect(path='xiadan.exe')` 一样能找到进程，还不依赖安装路径。`hexin.exe` 同理。

## 6. `start_trade_app` 三层策略（禁止改回盲目 kill+重启）

| 路径 | 条件 | 动作 | 耗时 |
|---|---|---|---|
| ① | 屏幕上已能看到 `login_account.png`（交易界面已在最前） | 直接 return，啥都不动 | 2-3s |
| ② | xiadan 进程在跑但主窗口被盖住/最小化 | connect + set_focus + maximize + ShowWindow(SW_SHOW) | 3-5s |
| ③ | 以上都不行（进程没跑或窗口完全不可见） | `_kill_xiadan()` + 从同花顺主程序间接启动 | 15-25s |

**99% 的场景走路径①秒返回**。只有在进程完全挂死或从未启动时才走到路径③。

## 7. DPI 缩放影响模板图片匹配

系统 DPI 缩放 150% 时，pyautogui 的 `locateOnScreen` 截图和模板图片如果分辨率不一致会完全匹配失败。**截取模板图片时必须和运行环境 DPI 完全一致**。如果将来换机器或改了系统缩放，所有 `assets/button_picture/trade_app/*.png` 模板都要重新截取。
