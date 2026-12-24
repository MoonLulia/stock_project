---
name: git-history-sanitize
description: 从 git 历史中彻底清除敏感信息（账户名缩写、券商全名、真实姓名等）。敏感信息不能只删当前工作区，已 commit 进历史的也必须用 git filter-repo 彻底清除。触发场景：用户要求清除历史 commit 中的敏感内容、账户脱敏不彻底需要重写历史、push 前发现历史 commit 残留敏感字符串。
---

# Git 历史敏感内容清除（git filter-repo）

**核心原则**：敏感信息不能只删当前工作区——**已 commit 进历史的也必须彻底清除**，否则别人翻历史 commit 仍能看到。删当前 + 留历史 = 没脱敏。

## 标准流程

（本仓库 2026-12-21 已执行过一次，全部 commit 重写、HEAD 变 `c5c02a1`）

1. `pip install git-filter-repo`，写 `replacements.txt`（逐行 `旧敏感字符串==>新抽象字符串`，**所有变体都要列**，含带空格变体如「南京证券 XCM」，漏一个就清不干净）
2. `git filter-repo --replace-text replacements.txt --force` 重写全部 commit
3. 验证：`git log --all -S "<旧缩写>"` 为空；`git rev-list --all --objects` 无残留路径
4. `git remote add origin <url>`（filter-repo 会清空 remote）→ `git push --force-with-lease` 覆盖远程
5. 重写后旧 commit hash 全变；本地旧备份（bundle 等）也必须删，否则旧敏感历史会从备份复活

## 关键注意事项

- **所有变体都要列**：替换字符串必须穷举，含带空格、带标点、大小写等变体，漏一个就清不干净
- **filter-repo 会清空 remote**：执行后必须重新 `git remote add origin`
- **push 用 `--force-with-lease` 而非 `--force`**：更安全，防止覆盖他人已推送的 commit
- **旧备份必须删**：本地 bundle、旧 clone 等都可能让敏感历史复活
- **重写历史是不可逆操作**：执行前确认这是用户明确要求的行为（属于 push 红线范畴，见 `redlines.md`）

## 替代方案（未 commit 到历史的场景）

如果敏感信息只是刚加入工作区但**尚未 commit**（或只在最近一个 commit），可以：
- 改 `.gitignore` + `git rm --cached <文件>` 移除追踪
- 若只在最新 commit，用 `git commit --amend` 或 `git reset` 重做

只有**敏感内容已经散布在多个历史 commit** 时才需要 filter-repo 全量重写。

## 与 push 前检查清单的关系

执行本技能前，先确认本次清除目标与 `redlines.md` 的「push 前检查清单」一致：`proxy_config.toml` / `cookie` / `account_mapping.toml` / `assets/` / `market_data/runtime` 下 csv / `output/`。快速总检：`git ls-files | Select-String -Pattern "proxy_config\.toml|cookie|account_mapping\.toml|^assets/|market_data/runtime|^output/"` 应为空。
