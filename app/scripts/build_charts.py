"""Build offline browser assets from Python Plotly. End users need no Python Plotly install."""
import json
import shutil
from importlib.metadata import distribution
from pathlib import Path
import sys
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

app = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(app))
from regions import TILES

web = app/"web"
figures = {
    "blocks": go.Treemap(tiling=dict(packing="squarify",pad=3),pathbar=dict(visible=False),
        marker=dict(line=dict(width=1,color="white")),texttemplate="%{label}<br><b>%{value} 篇</b>",
        textfont=dict(size=16,color="white"),hovertemplate="%{label}<br>%{value} 篇<extra></extra>"),
    "map": go.Scatter(mode="markers+text",marker=dict(symbol="square",line=dict(width=1,color="white")),
        hovertemplate="%{customdata}<extra></extra>"),
    "flow": go.Sankey(arrangement="snap",node=dict(pad=13,thickness=17,line=dict(width=0)),
        valueformat=".2f",link=dict(hovertemplate="%{customdata}<extra></extra>")),
}
settings = dict(tiles=TILES, traces={k:v.to_plotly_json() for k,v in figures.items()})
(web/"chart-spec.js").write_text("const chartSpec="+json.dumps(settings,ensure_ascii=False)+";\n","utf8")
(web/"plotly.min.js").write_text(get_plotlyjs(),"utf8")
dist=distribution("plotly")
license_file=next(f for f in dist.files if str(f).endswith("licenses/LICENSE.txt"))
shutil.copyfile(dist.locate_file(license_file),web/"plotly-LICENSE.txt")
