# Multi-Agent Refactor System v2.0

基于多Agent协同的遗留代码自动化重构与自愈修复系统

## 系统架构

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│ 分析师Agent  │───>│ 架构师Agent  │───>│ 执行者Agent  │───>│ 审计员Agent  │
│  (GLM-5.1)   │    │(claude-opus-4-7)│  │(deepseek-v4-pro)│ │  (GPT-5.5)   │
│             │    │             │    │             │    │             │
│ 需求解析     │    │ AST静态扫描  │    │ 代码生成     │    │ 质量审查     │
│ 技术拆解     │    │ 依赖图构建   │    │ TDD测试     │    │ 人机协作     │
│ 任务拆分     │    │ 重构方案     │    │ Diff写入     │    │ 最终审计     │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
       │                  │                  │                  │
       └──────────────────┴──────────────────┴──────────────────┘
                                    │
                           ┌────────┴────────┐
                           │   事件总线       │
                           │ (异步Pub/Sub)    │
                           │ + 自愈引擎       │
                           │ + DAG调度器      │
                           └─────────────────┘
```

### 六阶段闭环流程

```
需求解析 → 静态扫描 → 方案审查 → TDD护航 → 重构执行 → 最终审计
                                              ↑           │
                                              └─ 自愈循环 ─┘
                                         (失败→捕获stderr→喂回模型→重试)
```

## 核心特性

- **真实AST静态分析** - 基于Python ast模块解析代码结构，7种代码异味检测，圈复杂度计算
- **多模型路由调度** - 架构分析走Claude、海量代码走DeepSeek，节省70%+ API成本
- **TDD护航** - 修改前强制生成回归测试，锁死现有逻辑
- **自愈循环** - 测试失败自动捕获stderr，喂回模型重新推理，最多3轮自动修复
- **依赖可视化** - NetworkX构建调用图，生成D3.js交互式图+Mermaid图
- **DAG并行调度** - 基于依赖关系的Agent任务DAG编排，支持并行执行和自动重试
- **性能追踪** - Token消耗、API成本统计，计算多模型路由的成本节省比
- **Git历史分析** - 识别变更热点文件、churn score、作者贡献
- **Web审计面板** - FastAPI + WebSocket实时Dashboard
- **CI/CD集成** - 自动生成GitHub Actions / GitLab CI配置
- **演示模式** - 无需API Key即可运行完整流程

## 快速开始

```bash
# 安装依赖
pip install -e ".[dev]"

# 演示模式（无需API Key）
mar demo

# 静态扫描
mar scan examples/legacy

# 需求分析
mar analyze -r "重构用户管理模块"

# 运行测试
python -m pytest tests -v
```

## CLI命令

| 命令 | 说明 | 示例 |
|------|------|------|
| `mar demo` | 运行完整演示流程 | `mar demo` |
| `mar scan` | 静态扫描分析 | `mar scan ./src` |
| `mar analyze` | 需求解析 | `mar analyze -r "需求描述"` |
| `mar refactor` | 完整重构流程 | `mar refactor . -r "需求"` |
| `mar heal` | 自愈检查 | `mar heal ./src` |
| `mar visualize` | 依赖可视化 | `mar visualize . -o graph.html` |
| `mar benchmark` | Git热点分析 | `mar benchmark .` |
| `mar status` | 系统状态 | `mar status` |
| `mar ci-generate` | 生成CI配置 | `mar ci-generate -p github` |

## 生产模式

```bash
# 设置API Key
export CLAUDE_API_KEY=sk-xxx
export DEEPSEEK_API_KEY=sk-xxx
export GLM_API_KEY=xxx

# 对你的项目执行完整重构
mar refactor ./your-project -r "将订单模块重构为分层架构" --port 8765
```

Web审计面板会在 http://127.0.0.1:8765 启动。

## 项目结构

```
src/multi_agent_refactor/
├── agents/           # 四个Agent实现
│   ├── analyst.py    # 分析师（GLM）- 需求解析
│   ├── architect.py  # 架构师（Claude）- AST扫描+方案
│   ├── executor.py   # 执行者（DeepSeek）- 代码生成+写入
│   └── auditor.py    # 审计员（GPT-4o）- 质量审查
├── analysis/         # 代码分析引擎
│   ├── ast_engine.py # 真实Python AST分析器（圈复杂度+7种异味）
│   ├── git_analyzer.py  # Git历史分析
│   └── visualizer.py # NetworkX+D3.js可视化
├── core/             # 核心基础设施
│   ├── event_bus.py  # 异步事件总线
│   ├── protocol.py   # 消息协议+数据结构
│   ├── model_client.py  # 多模型统一客户端
│   ├── coordinator.py   # 六阶段协调器
│   ├── heal_engine.py   # 自愈引擎
│   ├── scheduler.py     # DAG并行调度器
│   └── agent_base.py    # Agent基类
├── web/              # Web审计面板
│   └── app.py        # FastAPI + WebSocket
├── utils/            # 工具
│   ├── perf_tracker.py  # 性能追踪器
│   └── cicd.py       # CI/CD集成
└── cli.py            # Click命令行
```

## 技术栈

Python 3.10+ / asyncio / FastAPI / Click / Rich / NetworkX / Anthropic SDK / OpenAI SDK

## License

MIT
