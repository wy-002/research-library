# 开发与运行

## 环境

- Python 3.12；
- SQLite（由 Python 标准库提供）；
- 浏览器：Chrome 或 Edge；
- 可选：Node.js（前端排序和浏览器回归）、Playwright、Conda。

推荐使用 Conda 环境 `research-library`：

```powershell
conda create -n research-library python=3.12
conda activate research-library
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

Windows 的脚本会优先读取 `conda info --base`，不写死个人安装路径。首次运行需要让 `conda` 能从 PATH 调用。

## 启动

复制 `config.example.json` 为 `config.json`（可选），然后运行：

```powershell
python -B -X utf8 app/server.py --open
```

服务只绑定 `127.0.0.1`。看板默认地址为 `http://127.0.0.1:8876/`。如果要停止服务，使用看板或 `停止系统.bat` 调用的本地停止接口。

根目录的 `.bat` 脚本是可选的 Windows 入口，实际逻辑调用 `app/server.py` 或 `app/cli.py`。

## 首次使用

空的 `data/library.db` 会在启动时创建。系统不会附带私人数据库、PDF、笔记、报告或期刊快照。导入自己的题录后，可在“期刊 → 核验与来源”检查公开更新，或把公开 CSV 放到 `imports/journal-rankings/` 再使用“导入本地快照”。

期刊快照的来源是公开第三方整理数据，不是官方实时服务。当前批量更新需要访问公开 GitHub 目录；离线时可导入本地快照。

## 模块边界

- 论文和阅读记录归文献台账/研究工作区；
- 期刊信息归 `app/jim/`；
- JIM 只读 `records`，不把当前分区写回论文表；
- 外部数据源适配集中在 `app/jim/service.py` 和 `app/jim/model.py`；
- 页面只消费 API，不自行推断分区；
- 服务端不直接调用 AI 模型。

完整设计见[系统设计与模块架构](DESIGN.md)。

## 回归测试

自包含的本地测试：

```powershell
python -B -X utf8 tests/metadata.py
python -B -X utf8 tests/acquisition.py
```

它们需要 Python 依赖、Chrome 和 Playwright。浏览器扩展测试在 WoS/Google Scholar 的模拟页面上运行。Node.js 用于检查前端脚本。

以下回归依赖一个已有题录、PDF 和笔记的本地库，公开仓库不提供测试数据，缺少对应目录时不会作为默认测试运行：

```powershell
python -B -X utf8 tests/rks.py
python -B -X utf8 tests/integration.py
python -B -X utf8 tests/atlas.py
```

期刊回归需要本机有公开 CSV 快照，并需要 Node.js。建议先在临时副本运行，不要对正式库写测试记录。

## 数据隐私

公开仓库不包含：

- SQLite 数据库和备份；
- PDF、笔记、报告、综述和其他个人内容；
- WoS/期刊原始导出数据或下载的期刊快照；
- 邮箱、联系人文件、登录凭据、API Key；
- 作者的本地路径和账户信息。

服务没有登录系统，这是因为它只面向本机回环地址；不要直接暴露到公网。需要远程协作时，应在网络层、认证层和备份层重新设计，而不是把本地服务端口直接开放。
