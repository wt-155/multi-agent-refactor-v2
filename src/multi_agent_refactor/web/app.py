"""Web审计面板 - FastAPI实时Dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Multi-Agent Refactor - 审计面板</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC',sans-serif;background:#0d1117;color:#c9d1d9;min-height:100vh}
.header{background:linear-gradient(135deg,#161b22 0%,#1a1f2b 100%);border-bottom:1px solid #30363d;padding:20px 32px;display:flex;align-items:center;gap:16px}
.header h1{font-size:20px;color:#58a6ff;font-weight:600}
.header .subtitle{font-size:13px;color:#8b949e}
.header .status{margin-left:auto;display:flex;align-items:center;gap:8px}
.header .dot{width:10px;height:10px;border-radius:50%;background:#3fb950;animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.5}}
.container{max-width:1400px;margin:0 auto;padding:24px 32px}
.stats{display:grid;grid-template-columns:repeat(5,1fr);gap:16px;margin-bottom:24px}
.stat-card{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:20px;transition:border-color .2s}
.stat-card:hover{border-color:#58a6ff}
.stat-number{font-size:36px;font-weight:700;color:#58a6ff;font-variant-numeric:tabular-nums}
.stat-label{font-size:13px;color:#8b949e;margin-top:4px}
.stat-card.success .stat-number{color:#3fb950}
.stat-card.warning .stat-number{color:#d29922}
.stat-card.danger .stat-number{color:#f85149}
.grid-2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:24px}
.card{background:#161b22;border:1px solid #30363d;border-radius:12px;overflow:hidden}
.card-header{padding:16px 20px;border-bottom:1px solid #21262d;font-weight:600;font-size:15px;display:flex;align-items:center;gap:8px}
.card-body{padding:16px 20px}
.event-stream{max-height:400px;overflow-y:auto;font-family:'Cascadia Code','Fira Code',monospace;font-size:12.5px;line-height:1.8}
.event{padding:4px 8px;border-left:3px solid transparent;margin-bottom:2px;transition:background .15s}
.event:hover{background:#1c2128}
.event.info{border-left-color:#58a6ff}
.event.success{border-left-color:#3fb950}
.event.warning{border-left-color:#d29922}
.event.error{border-left-color:#f85149}
.event .time{color:#484f58;margin-right:8px}
.event .source{color:#d2a8ff;margin-right:8px;font-weight:600}
.event .type{color:#79c0ff}
.review-card{border:1px solid #30363d;border-radius:8px;padding:16px;margin-bottom:12px}
.review-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
.badge{display:inline-block;padding:3px 10px;border-radius:12px;font-size:11px;font-weight:600}
.badge-approved{background:#1b4332;color:#3fb950}
.badge-rejected{background:#3d1f1f;color:#f85149}
.badge-pending{background:#3d3520;color:#d29922}
.badge-needs{background:#2d2000;color:#e3b341}
.score-ring{width:64px;height:64px;position:relative}
.score-ring svg{transform:rotate(-90deg)}
.score-ring .value{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:18px;font-weight:700}
.timeline{position:relative;padding-left:24px}
.timeline::before{content:'';position:absolute;left:7px;top:0;bottom:0;width:2px;background:#21262d}
.timeline-item{position:relative;padding-bottom:16px}
.timeline-item::before{content:'';position:absolute;left:-20px;top:4px;width:12px;height:12px;border-radius:50%;border:2px solid #30363d;background:#0d1117}
.timeline-item.active::before{border-color:#58a6ff;background:#58a6ff}
.timeline-item.done::before{border-color:#3fb950;background:#3fb950}
.timeline-item .phase-name{font-weight:600;font-size:14px}
.timeline-item .phase-detail{font-size:12px;color:#8b949e;margin-top:2px}
.ws-status{font-size:12px;color:#8b949e}
.ws-status.connected{color:#3fb950}
#toast{position:fixed;top:20px;right:20px;background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px 20px;display:none;z-index:100;font-size:13px}
</style>
</head>
<body>
<div class="header">
  <div>
    <h1>Multi-Agent Refactor System</h1>
    <div class="subtitle">实时审计监控面板 v2.0</div>
  </div>
  <div class="status">
    <div class="dot" id="statusDot"></div>
    <span class="ws-status" id="wsStatus">连接中...</span>
  </div>
</div>
<div class="container">
  <div class="stats">
    <div class="stat-card"><div class="stat-number" id="totalEvents">0</div><div class="stat-label">总事件数</div></div>
    <div class="stat-card success"><div class="stat-number" id="passed">0</div><div class="stat-label">测试通过</div></div>
    <div class="stat-card danger"><div class="stat-number" id="failed">0</div><div class="stat-label">测试失败</div></div>
    <div class="stat-card warning"><div class="stat-number" id="heals">0</div><div class="stat-label">自愈次数</div></div>
    <div class="stat-card"><div class="stat-number" id="reviews">0</div><div class="stat-label">审计记录</div></div>
  </div>
  <div class="grid-2">
    <div class="card">
      <div class="card-header">事件流</div>
      <div class="card-body"><div class="event-stream" id="eventStream"></div></div>
    </div>
    <div class="card">
      <div class="card-header">流水线时间线</div>
      <div class="card-body"><div class="timeline" id="timeline"></div></div>
    </div>
  </div>
  <div class="card">
    <div class="card-header">审计记录</div>
    <div class="card-body" id="reviewList"></div>
  </div>
</div>
<div id="toast"></div>
<script>
const ws=new WebSocket(`ws://${location.host}/ws/events`);
const stats={total:0,passed:0,failed:0,heals:0,reviews:0};
const phases=['analysis','architect','plan_review','tdd','execution','final_audit'];
const phaseNames={'analysis':'需求解析','architect':'静态扫描','plan_review':'方案审查','tdd':'TDD护航','execution':'重构执行','final_audit':'最终审计'};

ws.onopen=()=>{document.getElementById('wsStatus').textContent='已连接';document.getElementById('wsStatus').className='ws-status connected'};
ws.onclose=()=>{document.getElementById('wsStatus').textContent='已断开';document.getElementById('wsStatus').className='ws-status'};
ws.onmessage=(e)=>{
  const data=JSON.parse(e.data);
  addEvent(data);
  stats.total++;
  document.getElementById('totalEvents').textContent=stats.total;
  if(data.type?.includes('test.passed')){stats.passed++;document.getElementById('passed').textContent=stats.passed}
  if(data.type?.includes('test.failed')){stats.failed++;document.getElementById('failed').textContent=stats.failed}
  if(data.type?.includes('heal')){stats.heals++;document.getElementById('heals').textContent=stats.heals}
  if(data.type?.includes('audit')){stats.reviews++;document.getElementById('reviews').textContent=stats.reviews}
};

function addEvent(data){
  const stream=document.getElementById('eventStream');
  const cls=data.type?.includes('fail')||data.type?.includes('error')?'error':data.type?.includes('success')||data.type?.includes('pass')?'success':data.type?.includes('heal')?'warning':'info';
  const time=new Date().toLocaleTimeString('zh-CN');
  stream.innerHTML=`<div class="event ${cls}"><span class="time">${time}</span><span class="source">${data.source||''}</span><span class="type">${data.type||''}</span> ${JSON.stringify(data.data||{})}</div>`+stream.innerHTML;
  if(stream.children.length>200)stream.lastChild.remove();
}

function updateTimeline(phase,status){
  const tl=document.getElementById('timeline');
  if(!tl.children.length){
    phases.forEach(p=>{tl.innerHTML+=`<div class="timeline-item" id="phase-${p}"><div class="phase-name">${phaseNames[p]}</div><div class="phase-detail">等待中</div></div>`});
  }
  const el=document.getElementById(`phase-${phase}`);
  if(el){el.className=`timeline-item ${status}`;el.querySelector('.phase-detail').textContent=status==='done'?'已完成':status==='active'?'进行中':'等待中'}
}
phases.forEach((p,i)=>setTimeout(()=>updateTimeline(p,'done'),(i+1)*3000));
</script>
</body></html>"""


def create_web_app(coordinator: Any) -> FastAPI:
    """创建FastAPI Web应用."""
    from fastapi import Request

    app = FastAPI(title="Multi-Agent Refactor", version="2.0.0")
    ws_clients: list[WebSocket] = []

    # 注册事件总线的WebSocket转发
    async def broadcast_event(event: Any) -> None:
        data = {
            "type": event.type.value if hasattr(event.type, "value") else str(event.type),
            "source": event.source,
            "data": event.data,
            "timestamp": event.timestamp.isoformat() if hasattr(event, "timestamp") else "",
            "id": event.id if hasattr(event, "id") else "",
        }
        dead = []
        for ws in ws_clients:
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_clients.remove(ws)

    coordinator.event_bus.on_all(broadcast_event)

    @app.get("/", response_class=HTMLResponse)
    async def dashboard():
        return DASHBOARD_HTML

    @app.get("/api/status")
    async def api_status():
        return JSONResponse({
            "running": coordinator._running,
            "agents": coordinator.get_agent_stats(),
            "reviews": coordinator.auditor.reviews,
        })

    @app.get("/api/events")
    async def api_events(limit: int = 50):
        events = coordinator.event_bus.get_history(limit=limit)
        return JSONResponse([
            {"type": e.type.value, "source": e.source, "data": e.data, "id": e.id}
            for e in events
        ])

    @app.get("/api/reviews")
    async def api_reviews():
        return JSONResponse(coordinator.auditor.reviews)

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket):
        await websocket.accept()
        ws_clients.append(websocket)
        logger.info("WebSocket客户端已连接 (共%d个)", len(ws_clients))
        try:
            while True:
                await websocket.receive_text()  # 保持连接
        except WebSocketDisconnect:
            ws_clients.remove(websocket)
            logger.info("WebSocket客户端已断开")

    return app
