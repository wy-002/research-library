"""Descriptive counts for the local collection. No network access."""
from regions import address_parts
from collections import Counter, defaultdict
import json
import re
import unicodedata


def terms(value, split=True):
    value = unicodedata.normalize("NFKC", str(value or ""))
    parts = re.split(r"[;\n]", value) if split else [value]
    unique = {}
    for part in parts:
        label = " ".join(part.split()).strip()
        if label:
            unique.setdefault(label.casefold(), label)
    return list(unique.values())


# Only project explicit fields. Never infer an institution from an address.
FIELDS = {
    "机构": ("C3", "Affiliations", "Organizations", "Institutions"),
    "作者地址": ("C1", "Addresses", "Author Addresses"),
    "WoS 分类": ("WC", "Web of Science Categories", "WoS Categories", "wos_categories"),
    "扩展关键词": ("ID", "Keywords Plus", "Keywords Plus®", "keywords_plus"),
    "出版商": ("PU", "Publisher"),
    "语言": ("LA", "Language"),
    "开放获取类型": ("OA", "Open Access Designations", "Open Access Types"),
    "WoS 索引": ("WE", "Web of Science Index", "Web of Science Indexes"),
    "基金原文": ("FU", "Funding Orgs", "Funding Agencies", "Funding Orgs."),
    "电子 ISSN": ("EI", "eISSN"),
    "提前在线": ("EA", "Early Access Date"),
    "文章号": ("AR", "Article Number"),
    "ORCID": ("OI", "ORCIDs"),
    "研究者标识": ("RI", "Researcher Ids", "ResearcherIDs"),
    "会议时间": ("CY", "Conference Date"),
    "会议地点": ("CL", "Conference Location"),
    "会议名称": ("CT", "Conference Title"),
    "发表年原值": ("PY", "Publication Year"),
    "导出日期": ("DA", "Date of Export"),
}
EXTRA = ("WoS 分类", "扩展关键词", "出版商", "语言", "开放获取类型", "WoS 索引")


def sources(db, rid=None):
    clause = "rid is not null" if rid is None else "rid=?"
    for paper, batch, line, raw in db.execute(
        f"select rid,batch,id,raw from intake where {clause} order by batch,id",
        () if rid is None else (rid,),
    ):
        try:
            row = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(row, dict):
            continue
        lower = {k.strip().casefold(): v for k,v in row.items() if v}
        values = {}
        for name, aliases in FIELDS.items():
            for key in aliases:
                # BibTeX ID is a citation key, not Keywords Plus.
                value = row.get(key) if len(key)==2 else lower.get(key.casefold())
                if key == "ID" and "ENTRYTYPE" in row:
                    continue
                if value and str(value).strip():
                    values[name] = str(value).strip()
                    break
        if values:
            yield paper, dict(batch=batch, line=line, fields=values)


def enrich(db, records):
    # First nonempty value per field, consistent with intake's fill-only rule.
    selected = {r["id"]: {} for r in records}
    differences = defaultdict(set)
    for rid, source in sources(db):
        if rid in selected:
            for key, value in source["fields"].items():
                first = selected[rid].setdefault(key, value)
                if key in (*EXTRA, "机构", "作者地址") and first != value:
                    if {v.casefold() for v in terms(first)} != {v.casefold() for v in terms(value)}:
                        differences[rid].add(key)
    labels = defaultdict(dict)
    for r in records:
        raw = selected[r["id"]]
        r["sourceDifferences"] = sorted(differences[r["id"]])
        parts = dict(address_parts(raw.get("作者地址")))
        r["regionEvidence"] = list(parts.items())
        r["facets"] = {"国家与地区": sorted(set(filter(None, parts.values())))}
        raw["开放获取类型"] = raw.get("开放获取类型", "").replace(",", ";")
        for name, value in (("作者关键词", r["keywords"]), ("机构", raw.get("机构")),
                            ("期刊", r["journal"]), ("发表年", r["year"]),
                            ("研究方向", r["research_areas"]), ("文献类型", r["doc_type"]),
                            *((key, raw.get(key)) for key in EXTRA)):
            r["facets"][name] = [
                labels[name].setdefault(v.casefold(), v)
                for v in terms(value, name not in ("期刊", "发表年", "出版商"))
            ]


def breakdown(papers):
    lines = ["", "## 活动文献的研究分布", "",
             f"本期涉及 {len(papers)} 篇。每篇对每个类别或组合只计一次，多值采用全计数。机构取 WoS C3 或明确机构字段，未合并机构别名。",
             "", "|维度|有记录 / 涉及篇数|缺失|前五项（篇）|", "|---|---:|---:|---|"]
    def top(items):
        return "、".join(f"{k}（{n}）" for k,n in items.most_common(5)).replace("|", r"\|") or "—"
    for key in ("作者关键词","机构","期刊","发表年","研究方向",*EXTRA):
        groups = [r["facets"][key] for r in papers if r["facets"][key]]
        line = top(Counter(v for g in groups for v in g))
        lines.append(f"|{key}|{len(groups)} / {len(papers)}|{len(papers)-len(groups)}|{line}|")
    for key in ("期刊","机构"):
        pairs = Counter((a,b) for r in papers for a in r["facets"]["作者关键词"] for b in r["facets"][key])
        lines += ["", f"作者关键词 × {key}（共同出现篇数）", "",
                  "、".join(f"{a} × {b}（{n}）" for (a,b),n in pairs.most_common(5)) or "暂无可配对记录。"]
    return lines
