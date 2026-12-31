# 科研文献与知识库

一个本地优先的科研文献、阅读记录、证据复核与期刊信息工作台。使用 Python、SQLite 和本地浏览器界面，数据留在本机；不需要账号、API Key、联系邮箱或付费服务。

> 这是清理后的公开版本。个人数据库、PDF、笔记、报告、备份、期刊原始数据、本机路径和联系人信息不在仓库中。

## 功能

- **文献台账**：WoS、XLSX、CSV、RIS 导入，去重，PDF 归档与关联，题录扩展字段，当前库内被引评分。
- **阅读与分析**：概览、全文分析、图表笔记、深度分析、阅读计时和阶段记录。
- **知识与证据**：知识条目、原文证据、跨文献关系、人工确认、独立核验和版本历史。
- **期刊智能 JIM**：JCR、中科院、新锐分区；期刊实体、标识、论文关联；来源观测、确认结果和只读摘要三层模型；覆盖率、核验和公开快照更新。
- **期刊档案**：按刊名、ISSN/eISSN、体系、分区、状态和本库论文数检索，查看全部类别、版本和本库论文。
- **分区排序**：Q1/1区最优，支持“最优 → 最差 / 最差 → 最优”；无分区、未录入、待核验不与有效分区混排。
- **全文获取**：本地文件、内置公开直连、匿名 OpenAlex 和 PyPaperRetriever Crossref 发现；不调用需要联系邮箱的外部路径。
- **浏览器扩展**：在 Web of Science、Google Scholar 结果旁显示本地收录、PDF 和阅读状态。

## 快速开始

要求 Python 3.12，推荐 Chrome 或 Edge。项目以 Windows 为主要启动环境，Python 服务本身不依赖 Windows 专属库。

```powershell
conda create -n research-library python=3.12
conda activate research-library
pip install -r requirements.txt
Copy-Item config.example.json config.json
python -B -X utf8 app/server.py --open
```

服务只监听 `127.0.0.1`，默认看板地址为 `http://127.0.0.1:8876/`。首次启动会在 `data/library.db` 创建空库。

在“期刊 → 核验与来源”中点击“检查公开更新”，可从 ShowJCR 下载 JCR、中科院和新锐公开 CSV 快照。也可以把 CSV 放入 `imports/journal-rankings/` 后点击“导入本地快照”。这些快照不会随仓库分发。

详细步骤：

- [使用指南](docs/USER_GUIDE.md)
- [系统设计与模块架构](docs/DESIGN.md)
- [开发与运行](docs/DEVELOPMENT.md)
- [隐私、来源与许可](docs/PRIVACY_AND_SOURCES.md)
- [全文获取](docs/全文获取.md)

## 模块结构

```text
app/
  ledger.py intake.py       文献台账与导入
  study.py rks.py           研究工作区、知识与证据
  quality.py scholar.py     质量、复核与历史
  analysis.py bibliometrics.py 报告、统计和分类
  acquisition/              公开全文发现与下载队列
  jim/                      独立期刊智能领域模块
  web/                      看板、详情、期刊档案和排序
  extension/                可选的浏览器状态扩展
templates/                  全文、图表和深度分析模板
skills/                     可选的 Codex 操作流程
tests/                      回归脚本（部分依赖自有机库或公开快照）
```

JIM 是系统内部的独立领域模块，采用同一进程、同一 SQLite 和独立数据表域，而不是单独的微服务。论文表 `records` 不增加期刊分区字段；论文通过 `record_journal_links` 关联期刊实体。完整图和数据流见[设计文档](docs/DESIGN.md)。

## 隐私与安全

- 服务默认只绑定回环地址，没有云端账号或登录系统；不要直接把端口暴露到公网。
- 不保存联系邮箱、登录凭据、API Key 或机构 Cookie。
- 外部网络只用于公开的期刊快照、公开文献索引与开放 PDF；来源拒绝访问时停止，不绕过验证码或访问限制。
- AI 页面只生成并复制指令，不在服务端调用模型；原文、AI 提取、个人判断和人工确认分开记录。
- 公开仓库不包含个人数据。提交问题或部署前，请阅读[隐私说明](docs/PRIVACY_AND_SOURCES.md)。

## 测试

基础的一键回归：

```powershell
python -B -X utf8 tests/metadata.py
python -B -X utf8 tests/acquisition.py
```

`metadata.py` 和 `acquisition.py` 使用自包含夹具，需要安装项目依赖、Playwright 和 Chrome。Node.js 用于检查前端脚本。期刊快照回归需要先有公开 CSV；依赖完整个人库的历史回归脚本在没有对应本地数据时会跳过。

## 数据来源与第三方代码

期刊分区来源、许可边界和处置规则见[隐私、来源与许可](docs/PRIVACY_AND_SOURCES.md)。`app/vendor` 和 `app/web` 中的第三方组件保留各自许可证。本仓库没有自动添加开源许可证；对外分发或再发布前，请先为项目选择许可证，并遵守第三方数据条款。
