---
name: git-history-sanitize
description: 从 git 历史中彻底清除敏感信息（账户名缩写、券商全名、真实姓名等）。敏感信息不能只删当前工作区，已 commit 进历史的也必须用 git filter-repo 彻底清除。触发场景：用户要求清除历史 commit 中的敏感内容、账户脱敏不彻底需要重写历史、push 前发现历史 commit 残留敏感字符串。
---

# Git 历史敏感内容清除（git filter-repo）

**核心原则**：敏感信息不能只删当前工作区——**已 commit 进历史的也必须彻底清除**，否则别人翻历史 commit 仍能看到。删当前 + 留历史 = 没脱敏。

## 标准流程

（本仓库已执行两次：2026-12-21、2027-01-02。每次重写后所有 commit hash 全变，所以本文件不记 hash，只记方法与坑）

1. `pip install git-filter-repo`，写 `replacements.txt`（逐行 `旧敏感字符串==>新抽象字符串`，**所有变体都要列**，含带空格变体如「某券商 某姓名」，漏一个就清不干净）
2. `git filter-repo --replace-text replacements.txt --force` 重写全部 commit
3. 验证四维全空才算干净：commit message、历史路径（`rev-list --all --objects`）、blob 内容（`cat-file --batch` 逐行扫）、`git log -S`
4. `git remote add origin <url>`（filter-repo 会清空 remote）→ `git push --force-with-lease` 覆盖远程
5. 重写后旧 commit hash 全变；本地旧备份（bundle 等）也必须删，否则旧敏感历史会从备份复活

## 关键注意事项

- **所有变体都要列**：替换字符串必须穷举，含带空格、带标点、大小写等变体，漏一个就清不干净
- **替换顺序：长串在前、短串在后**。`--replace-text` 的 literals 是**按文件行序逐条串行替换**（`apply_replace_text` 里 `for literal, replacement in ...` 反复 `.replace`）。先替裸短串会把长串改坏：`user_<敏感串>.png` 被 `<敏感串>==>wechat_target` 变成 `user_wechat_target.png` 后，`user_<敏感串>.png` 这条规则再也匹配不到，结果是个错名。
- **`--replace-text` 不改 commit message**：它只作用于 blob 内容，message 得用 `--replace-message`，且必须单独验证（`git log --all --format=%H%x09%B` 逐行搜）。
- **`--replace-text` 只作用于文本 blob**：前 8KB 含 `\0` 的二进制文件跳过。图片、字体等二进制里藏的敏感信息它清不掉。
- **`.git/filter-repo/already_ran` 残留会让重跑直接崩**：该文件存在且超过一天时，filter-repo 会问「是否视为上次运行的延续 (Y/N)」，AI 的 RunCommand 是非交互（stdin 立刻 EOF），直接 `EOFError` 退出。**重跑前先 `Remove-Item .git\filter-repo\already_ran`**。
- **本地克隆不被认作 fresh clone**：`git clone . xxx` 走硬链接，filter-repo 报 `does not look like a fresh clone (expected freshly packed repo)`。要么 `git clone --no-local`，要么加 `--force`。
- **filter-repo 连本地远程跟踪引用一起清掉**：不只 remote 配置没了，`origin/main` 这个本地 ref 也消失，重写后 `git branch -vv` 显示无 upstream，`--set-upstream-to=origin/main` 会失败（ref 不存在）。
- **push 前禁止 `git fetch` / `git pull`**：远程仍是旧历史，一 fetch 就把含敏感信息的旧 commit 拉回本地，白重写。
- **验证四维缺一不可**：只查 `git log -S` 不够——它只报「出现次数发生变化的 commit」，漏掉 commit message 与历史路径。必须 message / 路径 / blob 内容 / `-S` 四样全查。
- **用 HEAD tree 哈希证明内容没被误改**：重写前后各取一次 `git rev-parse 'HEAD^{tree}'`，相等即说明 HEAD 内容完全未变（只改了历史，工作区文件没被动）。
- **先在小克隆上试跑**：仓库不大时（本仓库约 2MB）先 `git clone --no-local . scratch/rewrite_test`，在克隆里跑一遍并验证产物，确认替换顺序与结果无误再动真仓库。重写不可逆，试跑成本极低。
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

执行本技能前，先确认本次清除目标与 `redlines.md` 的「push 前检查清单」一致：`proxy_config.toml` / `cookie` / `account_mapping.toml` / `wechat_config.toml` / `assets/` / `market_data/runtime` 下 csv / `output/`。快速总检：`git ls-files | Select-String -Pattern "proxy_config\.toml|cookie|account_mapping\.toml|wechat_config\.toml|^assets/|market_data/runtime|^output/"` 应为空。
