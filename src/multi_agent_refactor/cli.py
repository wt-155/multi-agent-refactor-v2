"""CLI工具 - Click命令行入口."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.tree import Tree
from rich import box

from multi_agent_refactor.config import load_config

console = Console(force_terminal=True, width=120)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@click.group()
@click.option("--config", "-c", default=None, help="配置文件路径")
@click.option("--demo", is_flag=True, help="演示模式（无需API Key）")
@click.option("--log-level", default="INFO", help="日志级别")
@click.pass_context
def cli(ctx: click.Context, config: str | None, demo: bool, log_level: str) -> None:
    """Multi-Agent Refactor - 基于多Agent协同的遗留代码自动化重构系统"""
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config)
    ctx.obj["demo"] = demo
    setup_logging(log_level)
    if demo:
        ctx.obj["config"].enable_demo_mode = True


@cli.command()
@click.argument("path", default=".")
@click.pass_context
def scan(ctx: click.Context, path: str) -> None:
    """静态扫描目标目录，分析代码结构和问题."""
    from multi_agent_refactor.analysis.ast_engine import StaticAnalysisEngine

    target = str(Path(path).resolve())
    console.print(f"\n[bold blue]扫描目标:[/] {target}\n")

    engine = StaticAnalysisEngine()

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as progress:
        task = progress.add_task("正在分析代码...", total=None)
        result = engine.analyze_directory(target)
        progress.update(task, completed=True)

    # 输出结果
    console.print(Panel(f"[bold green]扫描完成[/]", box=box.ROUNDED))

    table = Table(title="扫描摘要", box=box.SIMPLE_HEAVY)
    table.add_column("指标", style="cyan")
    table.add_column("数值", style="white", justify="right")
    table.add_row("文件总数", str(result["total_files"]))
    table.add_row("代码异味", str(result["total_smells"]))
    table.add_row("高危异味", str(result["high_severity_smells"]))
    for lang, count in result["languages"].items():
        table.add_row(f"  {lang}文件", str(count))
    console.print(table)

    # 代码异味详情
    if result["code_smells"]:
        console.print("\n[bold yellow]代码异味:[/]")
        smell_table = Table(box=box.SIMPLE)
        smell_table.add_column("文件", style="dim")
        smell_table.add_column("类型", style="cyan")
        smell_table.add_column("位置", style="white")
        smell_table.add_column("严重度", style="red")
        for smell in result["code_smells"][:20]:
            severity_style = "red" if smell.get("severity") == "high" else "yellow" if smell.get("severity") == "medium" else "dim"
            smell_table.add_row(
                smell.get("file", ""),
                smell.get("type", ""),
                f"L{smell.get('line', '?')}",
                f"[{severity_style}]{smell.get('severity', '?')}[/]",
            )
        console.print(smell_table)

    # 复杂度热点
    if result["complexity_hotspots"]:
        console.print("\n[bold yellow]复杂度热点 Top 5:[/]")
        for i, h in enumerate(result["complexity_hotspots"][:5], 1):
            console.print(f"  {i}. [cyan]{h['file']}[/] (复杂度: {h['complexity']})")


@cli.command()
@click.option("--requirement", "-r", prompt="需求描述", help="重构需求描述")
@click.option("--type", "-t", "req_type", default="feature", type=click.Choice(["feature", "bug", "performance"]))
@click.pass_context
def analyze(ctx: click.Context, requirement: str, req_type: str) -> None:
    """解析需求，生成结构化技术拆解文档."""
    from multi_agent_refactor.core.coordinator import Coordinator

    config = ctx.obj["config"]
    demo = ctx.obj["demo"]

    async def _run() -> dict[str, Any]:
        coordinator = Coordinator(config, demo=demo)
        await coordinator.start()
        try:
            result = await coordinator.analyze_only(requirement, req_type)
            return result
        finally:
            await coordinator.stop()

    result = asyncio.run(_run())

    console.print(Panel("[bold green]需求分析完成[/]", box=box.ROUNDED))
    console.print_json(json.dumps(result, ensure_ascii=False, indent=2))


@cli.command()
@click.argument("path", default=".")
@click.option("--requirement", "-r", prompt="重构需求", help="重构需求描述")
@click.option("--type", "-t", "req_type", default="feature")
@click.option("--web/--no-web", default=True, help="是否启动Web面板")
@click.option("--port", default=8765, help="Web面板端口")
@click.pass_context
def refactor(ctx: click.Context, path: str, requirement: str, req_type: str, web: bool, port: int) -> None:
    """执行完整重构流程：扫描 -> 方案 -> TDD -> 重构 -> 自愈 -> 审计."""
    from multi_agent_refactor.core.coordinator import Coordinator
    from multi_agent_refactor.web.app import create_web_app
    import uvicorn  # noqa: F811

    config = ctx.obj["config"]
    demo = ctx.obj["demo"]
    target = str(Path(path).resolve())

    console.print(Panel(
        f"[bold]完整重构流程[/]\n\n"
        f"目标: {target}\n"
        f"需求: {requirement}\n"
        f"模式: {'演示' if demo else '生产'}",
        title="Multi-Agent Refactor", box=box.DOUBLE,
    ))

    async def _run() -> dict[str, Any]:
        coordinator = Coordinator(config, demo=demo)
        await coordinator.start()

        if web:
            app = create_web_app(coordinator)
            config.web.port = port
            web_task = asyncio.create_task(
                asyncio.to_thread(uvicorn.run, app, host="127.0.0.1", port=port, log_level="warning")
            )
            console.print(f"[dim]审计面板: http://127.0.0.1:{port}[/]")

        try:
            result = await coordinator.execute_full_pipeline(requirement, target, req_type)
            return result
        finally:
            await coordinator.stop()

    result = asyncio.run(_run())

    # 输出结果
    summary = result.get("summary", {})
    console.print("\n")
    console.print(Panel(
        f"[bold]流程ID:[/] {summary.get('pipeline_id', 'N/A')}\n"
        f"[bold]耗时:[/] {summary.get('elapsed_seconds', 0)}s\n"
        f"[bold]扫描文件:[/] {summary.get('files_scanned', 0)}\n"
        f"[bold]发现问题:[/] {summary.get('smells_found', 0)}\n"
        f"[bold]重构文件:[/] {summary.get('files_refactored', 0)}\n"
        f"[bold]自愈成功:[/] {summary.get('healed', 0)}\n"
        f"[bold]审计评分:[/] {summary.get('quality_score', 0)}\n"
        f"[bold]审计结论:[/] [{'green' if result.get('success') else 'yellow'}]{summary.get('audit_verdict', 'N/A')}[/]\n"
        f"[bold]最终状态:[/] [{'[green]通过[/]' if result.get('success') else '[red]需关注[/]'}]",
        title="重构结果", box=box.DOUBLE,
    ))


@cli.command()
@click.argument("path", default=".")
@click.option("--max-retries", default=3, help="最大重试次数")
@click.pass_context
def heal(ctx: click.Context, path: str, max_retries: int) -> None:
    """自愈模式：运行测试，自动修复失败用例."""
    from multi_agent_refactor.core.coordinator import Coordinator

    config = ctx.obj["config"]
    config.testing.max_heal_retries = max_retries
    demo = ctx.obj["demo"]
    target = str(Path(path).resolve())

    console.print(f"[bold blue]自愈模式:[/] {target} (最大重试: {max_retries})\n")

    async def _run() -> None:
        coordinator = Coordinator(config, demo=demo)
        await coordinator.start()
        try:
            # 扫描找到测试文件
            scan_result = await coordinator.scan_only(target)
            console.print(f"扫描到 {scan_result['total_files']} 个文件，{scan_result['total_smells']} 个问题\n")

            if scan_result.get("complexity_hotspots"):
                console.print("[bold yellow]正在生成测试并尝试自愈...[/]\n")
                tdd_results = await coordinator._generate_tdd_tests(target, scan_result)
                for r in tdd_results:
                    for t in r.get("tests_generated", []):
                        console.print(f"  测试已生成: [cyan]{t['test_file']}[/]")
        finally:
            await coordinator.stop()

    asyncio.run(_run())


@cli.command()
@click.option("--port", default=8765, help="面板端口")
@click.pass_context
def dashboard(ctx: click.Context, port: int) -> None:
    """启动独立的审计监控面板."""
    from multi_agent_refactor.core.coordinator import Coordinator
    from multi_agent_refactor.web.app import create_web_app
    import uvicorn

    config = ctx.obj["config"]
    demo = True  # dashboard独立运行时默认demo模式

    coordinator = Coordinator(config, demo=demo)

    async def _run() -> None:
        await coordinator.start()
        app = create_web_app(coordinator)
        console.print(f"\n[bold green]审计面板已启动:[/] http://127.0.0.1:{port}")
        console.print("[dim]按 Ctrl+C 退出[/]\n")
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        console.print("\n[yellow]已退出[/]")


@cli.command()
@click.pass_context
def demo(ctx: click.Context) -> None:
    """运行完整演示（使用内置示例代码，无需API Key）."""
    from multi_agent_refactor.core.coordinator import Coordinator

    config = ctx.obj["config"]
    config.enable_demo_mode = True

    example_path = str(Path(__file__).parent.parent.parent.parent / "examples" / "legacy")
    if not Path(example_path).exists():
        # 使用内置的legacy示例
        _create_demo_files()
        example_path = str(Path(__file__).parent.parent.parent.parent / "examples" / "legacy")

    console.print(Panel(
        "[bold cyan]Multi-Agent Refactor 演示模式[/]\n\n"
        "本演示将展示完整的多Agent协作重构流程：\n"
        "1. 分析师Agent - 解析需求\n"
        "2. 架构师Agent - AST扫描代码\n"
        "3. TDD护航 - 生成回归测试\n"
        "4. 执行者Agent - 重构代码\n"
        "5. 自愈引擎 - 自动修复测试\n"
        "6. 审计员Agent - 质量审查\n\n"
        "[dim]无需API Key，使用内置Demo模型[/]",
        title="Demo", box=box.DOUBLE,
    ))

    async def _run() -> None:
        coordinator = Coordinator(config, demo=True)
        await coordinator.start()
        try:
            result = await coordinator.execute_full_pipeline(
                requirement="重构legacy/user_manager.py，将强耦合代码拆分为分层架构，提升可测试性",
                target_path=example_path,
                req_type="refactor",
            )
            return result
        finally:
            await coordinator.stop()

    result = asyncio.run(_run())
    summary = result.get("summary", {})

    console.print(Panel(
        f"流程ID: {summary.get('pipeline_id', 'N/A')}\n"
        f"耗时: {summary.get('elapsed_seconds', 0)}s\n"
        f"文件: {summary.get('files_scanned', 0)}  "
        f"异味: {summary.get('smells_found', 0)}  "
        f"重构: {summary.get('files_refactored', 0)}\n"
        f"审计: {summary.get('audit_verdict', 'N/A')}  "
        f"评分: {summary.get('quality_score', 0)}/100",
        title="Demo 结果", box=box.DOUBLE,
    ))


def _create_demo_files() -> None:
    """创建演示用遗留代码."""
    example_dir = Path(__file__).parent.parent.parent.parent / "examples" / "legacy"
    example_dir.mkdir(parents=True, exist_ok=True)

    (example_dir / "user_manager.py").write_text('''"""遗留代码 - 用户管理模块（强耦合、无测试）."""

class UserManager:
    def __init__(self):
        self.users = []
        self.db = None

    def create_user(self, data):
        if not data.get("name"):
            raise ValueError("Name required")
        if not data.get("email"):
            raise ValueError("Email required")
        if "@" not in data["email"]:
            raise ValueError("Invalid email")
        for u in self.users:
            if u["email"] == data["email"]:
                raise ValueError("Email already exists")
        user = {
            "id": len(self.users) + 1,
            "name": data["name"],
            "email": data["email"],
            "role": data.get("role", "user"),
        }
        self.users.append(user)
        if user["role"] == "admin":
            print("Admin created, sending notification...")
        return user

    def find_users(self, query):
        results = self.users
        if query.get("name"):
            results = [u for u in results if query["name"] in u["name"]]
        if query.get("email"):
            results = [u for u in results if query["email"] in u["email"]]
        if query.get("role"):
            results = [u for u in results if u["role"] == query["role"]]
        return results

    def delete_user(self, user_id):
        for i, u in enumerate(self.users):
            if u["id"] == user_id:
                return self.users.pop(i)
        raise ValueError("User not found")

    def update_user(self, user_id, data):
        for u in self.users:
            if u["id"] == user_id:
                u.update(data)
                return u
        raise ValueError("User not found")
''', encoding="utf-8")

    (example_dir / "__init__.py").write_text("", encoding="utf-8")
    console.print(f"[dim]演示文件已创建: {example_dir}[/]")


def main() -> None:
    cli()


# === 增强命令 ===

@cli.command()
@click.argument("path", default=".")
@click.option("--output", "-o", default="dependency_graph.html", help="输出HTML文件路径")
@click.pass_context
def visualize(ctx: click.Context, path: str, output: str) -> None:
    """生成依赖关系交互式可视化图."""
    from multi_agent_refactor.analysis.ast_engine import StaticAnalysisEngine
    from multi_agent_refactor.analysis.visualizer import DependencyVisualizer

    target = str(Path(path).resolve())
    console.print(f"[bold blue]分析目录:[/] {target}")

    engine = StaticAnalysisEngine()
    scan_result = engine.analyze_directory(target)

    viz = DependencyVisualizer()
    viz.build_from_scan(scan_result)
    metrics = viz.compute_metrics()

    # 输出图论指标
    table = Table(title="依赖图论指标", box=box.SIMPLE_HEAVY)
    table.add_column("指标", style="cyan")
    table.add_column("数值", style="white", justify="right")
    table.add_row("节点数", str(metrics.get("total_nodes", 0)))
    table.add_row("边数", str(metrics.get("total_edges", 0)))
    table.add_row("图密度", str(metrics.get("density", 0)))
    table.add_row("循环依赖", str(len(metrics.get("circular_dependencies", []))))
    table.add_row("连通分量", str(metrics.get("connected_components", 0)))
    table.add_row("最大分量", str(metrics.get("largest_component_size", 0)))
    console.print(table)

    # 最被依赖的节点
    most_depended = metrics.get("most_depended_on", [])
    if most_depended:
        console.print("\n[bold yellow]最被依赖的节点:[/]")
        for item in most_depended[:5]:
            console.print(f"  {item['node']} (入度: {item['in_degree']})")

    # 循环依赖
    cycles = metrics.get("circular_dependencies", [])
    if cycles:
        console.print("\n[bold red]循环依赖:[/]")
        for cycle in cycles[:5]:
            console.print(f"  {' -> '.join(cycle['cycle'])} (长度: {cycle['length']})")

    # 生成可视化HTML
    viz.save_html(output)
    console.print(f"\n[green]可视化页面已生成:[/] {output}")

    # 导出Mermaid
    mermaid = viz.to_mermaid()
    mermaid_file = output.replace(".html", ".mmd")
    Path(mermaid_file).write_text(mermaid, encoding="utf-8")
    console.print(f"[dim]Mermaid图已生成:[/] {mermaid_file}")


@cli.command()
@click.argument("path", default=".")
@click.pass_context
def benchmark(ctx: click.Context, path: str) -> None:
    """Git历史分析 - 识别高风险重构候选文件."""
    from multi_agent_refactor.analysis.git_analyzer import GitHistoryAnalyzer

    target = str(Path(path).resolve())
    console.print(f"[bold blue]Git历史分析:[/] {target}\n")

    analyzer = GitHistoryAnalyzer(target)

    async def _run() -> None:
        # 热点文件
        hotspots = await analyzer.analyze_hotspots(days=180)
        if hotspots:
            console.print("[bold yellow]变更热点文件 (180天):[/]")
            table = Table(box=box.SIMPLE)
            table.add_column("文件", style="cyan")
            table.add_column("变更次数", justify="right")
            table.add_column("风险", style="red")
            for h in hotspots[:15]:
                risk_style = "red" if h["risk"] == "high" else "yellow" if h["risk"] == "medium" else "dim"
                table.add_row(h["file"], str(h["changes"]), f"[{risk_style}]{h['risk']}[/]")
            console.print(table)
        else:
            console.print("[dim]未找到Git历史记录[/]")

        # 最近提交
        commits = await analyzer.get_recent_commits(limit=10)
        if commits:
            console.print("\n[bold yellow]最近提交:[/]")
            for c in commits[:10]:
                console.print(f"  [dim]{c['hash']}[/] {c['author']}: {c['message']}")

    asyncio.run(_run())


@cli.command()
@click.option("--platform", "-p", default="github", type=click.Choice(["github", "gitlab"]))
@click.option("--output", "-o", default=None, help="输出文件路径")
@click.pass_context
def ci_generate(ctx: click.Context, platform: str, output: str | None) -> None:
    """生成CI/CD集成配置文件."""
    from multi_agent_refactor.utils.cicd import CICDIntegration

    cicd = CICDIntegration()

    if platform == "github":
        content = cicd.generate_github_workflow()
        default_path = ".github/workflows/mar-scan.yml"
    else:
        content = cicd.generate_gitlab_ci()
        default_path = ".gitlab-ci.yml"

    out_path = output or default_path
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(content, encoding="utf-8")
    console.print(f"[green]CI/CD配置已生成:[/] {out_path}")
    console.print(f"[dim]平台: {platform}[/]")


@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """显示系统状态和Agent配置信息."""
    from multi_agent_refactor.config import load_config

    config = ctx.obj["config"]

    table = Table(title="系统配置", box=box.ROUNDED)
    table.add_column("组件", style="cyan")
    table.add_column("模型", style="white")
    table.add_column("Provider", style="green")
    table.add_column("Max Tokens", justify="right")
    table.add_column("Temperature", justify="right")

    agents_cfg = [
        ("分析师", config.agents.analyst),
        ("架构师", config.agents.architect),
        ("执行者", config.agents.executor),
        ("审计员", config.agents.auditor),
    ]
    for name, cfg in agents_cfg:
        has_key = bool(cfg.api_key)
        key_status = "[green]OK[/]" if has_key else "[red]未配置[/]"
        table.add_row(name, cfg.model, f"{cfg.provider} {key_status}", str(cfg.max_tokens), str(cfg.temperature))

    console.print(table)

    sys_table = Table(title="系统参数", box=box.ROUNDED)
    sys_table.add_column("参数", style="cyan")
    sys_table.add_column("值", style="white")
    sys_table.add_row("测试框架", config.testing.framework)
    sys_table.add_row("覆盖率阈值", f"{config.testing.coverage_threshold}%")
    sys_table.add_row("最大自愈重试", str(config.testing.max_heal_retries))
    sys_table.add_row("Git自动提交", str(config.git.auto_commit))
    sys_table.add_row("Web面板端口", str(config.web.port))
    sys_table.add_row("演示模式", str(config.enable_demo_mode))
    console.print(sys_table)


if __name__ == "__main__":
    main()
