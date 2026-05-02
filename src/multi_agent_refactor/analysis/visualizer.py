"""依赖可视化 - 基于NetworkX构建调用图并生成可视化数据."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import networkx as nx

logger = logging.getLogger(__name__)


class DependencyVisualizer:
    """依赖关系可视化器 - 构建调用图并生成D3.js可渲染的JSON."""

    def __init__(self) -> None:
        self.graph = nx.DiGraph()

    def build_from_scan(self, scan_result: dict[str, Any]) -> None:
        """从静态扫描结果构建有向图."""
        dep_graph = scan_result.get("dependency_graph", {})
        file_details = scan_result.get("file_details", [])

        # 添加文件节点
        for fd in file_details:
            self.graph.add_node(fd["path"], **{
                "type": "file",
                "language": fd.get("language", "unknown"),
                "complexity": fd.get("complexity", 0),
                "lines": fd.get("lines", 0),
                "smell_count": len(fd.get("smells", [])),
            })

        # 添加类节点和函数节点
        for fd in file_details:
            parent = fd["path"]
            for cls in fd.get("classes", []):
                cls_id = f"{parent}::{cls['name']}"
                self.graph.add_node(cls_id, type="class", name=cls["name"], complexity=cls.get("complexity", 0))
                self.graph.add_edge(parent, cls_id, type="contains")

            for func in fd.get("functions", []):
                func_id = f"{parent}::{func['name']}"
                self.graph.add_node(func_id, type="function", name=func["name"], complexity=func.get("complexity", 1))
                self.graph.add_edge(parent, func_id, type="contains")

                # 调用关系
                for call in func.get("calls", []):
                    # 在所有已知函数中查找
                    for other_file in file_details:
                        for other_func in other_file.get("functions", []):
                            if other_func["name"] == call and other_func["name"] != func["name"]:
                                other_id = f"{other_file['path']}::{other_func['name']}"
                                self.graph.add_edge(func_id, other_id, type="calls")

        # 文件间依赖
        for source, targets in dep_graph.items():
            for target in targets:
                if self.graph.has_node(source) and self.graph.has_node(target):
                    self.graph.add_edge(source, target, type="imports")

    def compute_metrics(self) -> dict[str, Any]:
        """计算图论指标."""
        if not self.graph.nodes:
            return {}

        metrics: dict[str, Any] = {
            "total_nodes": self.graph.number_of_nodes(),
            "total_edges": self.graph.number_of_edges(),
            "density": round(nx.density(self.graph), 4),
        }

        # 度中心性（找出连接最多的节点）
        in_deg = dict(self.graph.in_degree())
        out_deg = dict(self.graph.out_degree())
        top_in = sorted(in_deg.items(), key=lambda x: x[1], reverse=True)[:10]
        top_out = sorted(out_deg.items(), key=lambda x: x[1], reverse=True)[:10]

        metrics["most_depended_on"] = [{"node": n, "in_degree": d} for n, d in top_in if d > 0]
        metrics["most_dependencies"] = [{"node": n, "out_degree": d} for n, d in top_out if d > 0]

        # 循环依赖检测
        try:
            cycles = list(nx.simple_cycles(self.graph))
            metrics["circular_dependencies"] = [
                {"cycle": cycle[:5], "length": len(cycle)}
                for cycle in cycles[:10]
            ]
        except nx.NetworkXError:
            metrics["circular_dependencies"] = []

        # 连通分量
        undirected = self.graph.to_undirected()
        components = list(nx.connected_components(undirected))
        metrics["connected_components"] = len(components)
        metrics["largest_component_size"] = max(len(c) for c in components) if components else 0

        return metrics

    def to_d3_json(self) -> dict[str, Any]:
        """导出为D3.js力导向图的JSON格式."""
        nodes = []
        node_colors = {
            "file": "#58a6ff",
            "class": "#3fb950",
            "function": "#d29922",
        }

        for node_id in self.graph.nodes:
            data = self.graph.nodes[node_id]
            nodes.append({
                "id": node_id,
                "label": data.get("name", Path(node_id).name if "::" not in node_id else node_id.split("::")[-1]),
                "type": data.get("type", "file"),
                "color": node_colors.get(data.get("type", ""), "#8b949e"),
                "size": max(8, min(30, data.get("complexity", 1) * 3)),
                "complexity": data.get("complexity", 0),
            })

        edges = []
        edge_colors = {
            "imports": "#58a6ff",
            "contains": "#30363d",
            "calls": "#d29922",
        }

        for source, target, data in self.graph.edges(data=True):
            edges.append({
                "source": source,
                "target": target,
                "type": data.get("type", "unknown"),
                "color": edge_colors.get(data.get("type", ""), "#30363d"),
            })

        return {"nodes": nodes, "edges": edges}

    def to_mermaid(self) -> str:
        """导出为Mermaid图表语法."""
        lines = ["graph LR"]
        node_map: dict[str, str] = {}
        counter = 0

        for node_id in self.graph.nodes:
            counter += 1
            nid = f"N{counter}"
            node_map[node_id] = nid
            data = self.graph.nodes[node_id]
            label = data.get("name", Path(node_id).name if "::" not in node_id else node_id.split("::")[-1])
            ntype = data.get("type", "file")

            if ntype == "file":
                lines.append(f'    {nid}[/{label}/]')  # 平行四边形
            elif ntype == "class":
                lines.append(f'    {nid}[{label}]')  # 矩形
            else:
                lines.append(f'    {nid}({label})')  # 圆角

        for source, target, data in self.graph.edges(data=True):
            s = node_map.get(source, "")
            t = node_map.get(target, "")
            if s and t:
                etype = data.get("type", "")
                if etype == "calls":
                    lines.append(f"    {s} -->|calls| {t}")
                elif etype == "imports":
                    lines.append(f"    {s} --> {t}")
                elif etype == "contains":
                    lines.append(f"    {s} --> {t}")

        return "\n".join(lines)

    def save_html(self, output_path: str) -> None:
        """生成可交互的HTML可视化页面."""
        d3_data = self.to_d3_json()
        metrics = self.compute_metrics()

        html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><title>依赖关系图</title>
<script src="https://d3js.org/d3.v7.min.js"></script>
<style>
body{{margin:0;background:#0d1117;color:#c9d1d9;font-family:sans-serif}}
#graph{{width:100%;height:80vh}}
#info{{position:fixed;top:20px;right:20px;background:#161b22;border:1px solid #30363d;border-radius:8px;padding:16px;max-width:320px;font-size:13px}}
#info h3{{color:#58a6ff;margin:0 0 8px}}
.metric{{margin:4px 0}}
.metric .label{{color:#8b949e}}
.metric .value{{color:#c9d1d9;font-weight:600}}
svg text{{font-size:10px;fill:#c9d1d9}}
.link{{stroke-opacity:0.6}}
.node circle{{stroke:#0d1117;stroke-width:1.5px;cursor:pointer}}
</style>
</head>
<body>
<div id="info">
<h3>依赖关系图</h3>
<div class="metric"><span class="label">节点: </span><span class="value">{metrics.get('total_nodes', 0)}</span></div>
<div class="metric"><span class="label">边: </span><span class="value">{metrics.get('total_edges', 0)}</span></div>
<div class="metric"><span class="label">密度: </span><span class="value">{metrics.get('density', 0)}</span></div>
<div class="metric"><span class="label">循环依赖: </span><span class="value">{len(metrics.get('circular_dependencies', []))}</span></div>
<div class="metric"><span class="label">连通分量: </span><span class="value">{metrics.get('connected_components', 0)}</span></div>
<hr style="border-color:#21262d">
<div style="font-size:12px;color:#8b949e">
<span style="color:#58a6ff">蓝色</span>=文件 &nbsp;
<span style="color:#3fb950">绿色</span>=类 &nbsp;
<span style="color:#d29922">橙色</span>=函数<br>
<span style="color:#d29922">橙线</span>=调用 &nbsp;
<span style="color:#58a6ff">蓝线</span>=导入
</div>
</div>
<div id="graph"></div>
<script>
const data = {json.dumps(d3_data)};
const svg = d3.select("#graph").append("svg").attr("width","100%").attr("height","100%");
const width = window.innerWidth, height = window.innerHeight * 0.8;

const simulation = d3.forceSimulation(data.nodes)
  .force("link", d3.forceLink(data.edges).id(d=>d.id).distance(80))
  .force("charge", d3.forceManyBody().strength(-200))
  .force("center", d3.forceCenter(width/2, height/2))
  .force("collision", d3.forceCollide().radius(d=>d.size+5));

const link = svg.append("g").selectAll("line").data(data.edges).join("line")
  .attr("class","link").attr("stroke",d=>d.color).attr("stroke-width",1.5)
  .attr("marker-end","url(#arrow)");

svg.append("defs").append("marker").attr("id","arrow").attr("viewBox","0 -5 10 10")
  .attr("refX",20).attr("refY",0).attr("markerWidth",6).attr("markerHeight",6)
  .attr("orient","auto").append("path").attr("d","M0,-5L10,0L0,5").attr("fill","#30363d");

const node = svg.append("g").selectAll("circle").data(data.nodes).join("circle")
  .attr("r",d=>d.size).attr("fill",d=>d.color).call(d3.drag()
    .on("start",(e,d)=>{if(!e.active)simulation.alphaTarget(0.3).restart();d.fx=d.x;d.fy=d.y})
    .on("drag",(e,d)=>{d.fx=e.x;d.fy=e.y})
    .on("end",(e,d)=>{if(!e.active)simulation.alphaTarget(0);d.fx=null;d.fy=null}));

node.append("title").text(d=>`${{d.label}} (${d.type}) complexity=${{d.complexity}}`);

simulation.on("tick",()=>{
  link.attr("x1",d=>d.source.x).attr("y1",d=>d.source.y).attr("x2",d=>d.target.x).attr("y2",d=>d.target.y);
  node.attr("cx",d=>d.x).attr("cy",d=>d.y);
});
</script>
</body></html>"""

        Path(output_path).write_text(html, encoding="utf-8")
        logger.info("可视化页面已保存: %s", output_path)
