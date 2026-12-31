# 隐私、来源与许可

## 本地优先

系统默认只监听 `127.0.0.1`，不提供账号登录、云同步或远程遥测。阅读数据、个人笔记、PDF、报告和备份保留在本机目录。

## 不收集的信息

- 不要求登录 WoS、Google Scholar、出版商或其他外部账号；
- 不收集、保存或转发联系邮箱；
- 不接受 API Key、付费凭证或机构 Cookie；
- 浏览器扩展只显示本地状态，不把题录发送到服务器；
- 服务端不调用 AI 模型；复制到外部的指令由用户自行决定是否执行。

## 公开数据来源

| 用途 | 来源 | 说明 |
|---|---|---|
| JCR、中科院、新锐快照 | [ShowJCR](https://github.com/hitfyd/ShowJCR) | 公开 GitHub 整理的第三方快照，不是官方实时服务 |
| 期刊/论文基础索引 | [OpenAlex](https://openalex.org/) | 匿名查询；只作为公开索引和身份辅助 |
| DOI 元数据 | [Crossref](https://www.crossref.org/) | 公开元数据；通过 PyPaperRetriever 的 Crossref 发现使用 |
| 开放 PDF | 内置 HTTPS 白名单与开放来源 | 包含 PLOS、Frontiers、arXiv、MDPI、HAL、Zenodo、PMC 等限定路线 |

系统不使用 Unpaywall、NCBI 的邮箱参数路径，不使用 Sci-Hub，不调用需要付费、申请、API Key 或登录的来源。SCImago 的 SJR 分区在未来如接入，会作为独立体系保存，不能混作 JCR。

## 第三方数据版权

期刊分区和指标数据的版权属于原发布机构或整理者。本系统只在用户本机保存和展示，公开仓库不包含原始分区 CSV、数据库快照或可再分发的数据副本。使用时应遵守来源说明，正式评价应回查来源。

## 第三方代码

`app/vendor` 中的第三方 Python 包、`app/web/plotly.min.js` 等保留各自的许可证和版权声明。项目没有把第三方代码重新标记为自有代码。
