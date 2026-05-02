"""AST静态分析引擎 - 真正的代码结构解析."""

from __future__ import annotations

import ast
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 支持的语言
SUPPORTED_EXTENSIONS = {
    ".py": "python", ".js": "javascript", ".ts": "typescript",
    ".jsx": "javascript", ".tsx": "typescript",
}


@dataclass
class FunctionInfo:
    """函数/方法信息."""
    name: str
    lineno: int
    end_lineno: int
    args: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    is_method: bool = False
    is_async: bool = False
    complexity: int = 1
    docstring: str = ""
    calls: list[str] = field(default_factory=list)  # 调用的其他函数


@dataclass
class ClassInfo:
    """类信息."""
    name: str
    lineno: int
    end_lineno: int
    bases: list[str] = field(default_factory=list)
    methods: list[FunctionInfo] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    docstring: str = ""
    decorators: list[str] = field(default_factory=list)


@dataclass
class ImportInfo:
    """导入信息."""
    module: str
    names: list[str] = field(default_factory=list)
    is_from: bool = False
    lineno: int = 0
    alias: str = ""


@dataclass
class FileAnalysis:
    """单个文件的分析结果."""
    path: str
    language: str
    size: int = 0
    lines: int = 0
    imports: list[ImportInfo] = field(default_factory=list)
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    global_variables: list[str] = field(default_factory=list)
    complexity: int = 0
    smells: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "language": self.language,
            "size": self.size,
            "lines": self.lines,
            "imports": [{"module": i.module, "names": i.names, "is_from": i.is_from} for i in self.imports],
            "classes": [
                {
                    "name": c.name, "lineno": c.lineno, "bases": c.bases,
                    "methods": [m.name for m in c.methods],
                    "complexity": sum(m.complexity for m in c.methods),
                }
                for c in self.classes
            ],
            "functions": [
                {"name": f.name, "lineno": f.lineno, "args": f.args, "complexity": f.complexity, "calls": f.calls}
                for f in self.functions
            ],
            "complexity": self.complexity,
            "smells": self.smells,
        }


class PythonASTAnalyzer:
    """基于Python AST的深度代码分析器."""

    def analyze_file(self, file_path: str) -> FileAnalysis:
        """分析单个Python文件."""
        path = Path(file_path)
        content = path.read_text(encoding="utf-8", errors="replace")

        result = FileAnalysis(
            path=str(path),
            language="python",
            size=len(content),
            lines=len(content.splitlines()),
        )

        try:
            tree = ast.parse(content, filename=str(path))
        except SyntaxError as e:
            logger.warning("语法错误 %s: %s", path, e)
            result.smells.append({"type": "syntax_error", "message": str(e), "line": e.lineno or 0})
            return result

        # 解析导入
        result.imports = self._extract_imports(tree)
        # 解析类
        result.classes = self._extract_classes(tree)
        # 顶层函数
        result.functions = self._extract_functions(tree, is_method=False)
        # 全局变量
        result.global_variables = self._extract_globals(tree)
        # 总复杂度
        result.complexity = (
            sum(f.complexity for f in result.functions)
            + sum(sum(m.complexity for m in c.methods) for c in result.classes)
        )
        # 代码异味检测
        result.smells = self._detect_smells(tree, content, result)

        return result

    def _extract_imports(self, tree: ast.Module) -> list[ImportInfo]:
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(ImportInfo(
                        module=alias.name, names=[alias.name],
                        lineno=node.lineno, alias=alias.asname or "",
                    ))
            elif isinstance(node, ast.ImportFrom):
                names = [a.name for a in node.names]
                imports.append(ImportInfo(
                    module=node.module or "", names=names, is_from=True, lineno=node.lineno,
                ))
        return imports

    def _extract_classes(self, tree: ast.Module) -> list[ClassInfo]:
        classes = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                methods = []
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods.append(self._function_info(item, is_method=True))

                classes.append(ClassInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=node.end_lineno or node.lineno,
                    bases=[self._get_name(b) for b in node.bases],
                    methods=methods,
                    docstring=ast.get_docstring(node) or "",
                    decorators=[self._get_name(d) for d in node.decorator_list],
                ))
        return classes

    def _extract_functions(self, tree: ast.Module, is_method: bool = False) -> list[FunctionInfo]:
        functions = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(self._function_info(node, is_method))
        return functions

    def _function_info(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool) -> FunctionInfo:
        args = []
        for arg in node.args.args:
            if arg.arg != "self" and arg.arg != "cls":
                args.append(arg.arg)

        # 计算圈复杂度
        complexity = self._calc_complexity(node)

        # 提取函数调用
        calls = self._extract_calls(node)

        return FunctionInfo(
            name=node.name,
            lineno=node.lineno,
            end_lineno=node.end_lineno or node.lineno,
            args=args,
            decorators=[self._get_name(d) for d in node.decorator_list],
            is_method=is_method,
            is_async=isinstance(node, ast.AsyncFunctionDef),
            complexity=complexity,
            docstring=ast.get_docstring(node) or "",
            calls=calls,
        )

    def _calc_complexity(self, node: ast.AST) -> int:
        """计算圈复杂度（McCabe）."""
        complexity = 1
        for child in ast.walk(node):
            if isinstance(child, (ast.If, ast.While, ast.For, ast.ExceptHandler)):
                complexity += 1
            elif isinstance(child, ast.BoolOp):
                complexity += len(child.values) - 1
            elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                complexity += len(child.generators)
            elif isinstance(child, ast.Assert):
                complexity += 1
        return complexity

    def _extract_calls(self, node: ast.AST) -> list[str]:
        """提取函数内调用的其他函数名."""
        calls = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                name = self._get_call_name(child.func)
                if name:
                    calls.append(name)
        return calls

    def _get_call_name(self, node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        return ""

    def _extract_globals(self, tree: ast.Module) -> list[str]:
        globals_list = []
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        globals_list.append(target.id)
        return globals_list

    def _detect_smells(self, tree: ast.Module, content: str, analysis: FileAnalysis) -> list[dict[str, Any]]:
        """检测代码异味."""
        smells: list[dict[str, Any]] = []

        # 1. 过长函数 (>50行)
        for func in analysis.functions:
            length = func.end_lineno - func.lineno
            if length > 50:
                smells.append({
                    "type": "long_function", "name": func.name, "line": func.lineno,
                    "length": length, "severity": "high" if length > 100 else "medium",
                })

        for cls in analysis.classes:
            for method in cls.methods:
                length = method.end_lineno - method.lineno
                if length > 50:
                    smells.append({
                        "type": "long_method", "name": f"{cls.name}.{method.name}",
                        "line": method.lineno, "length": length,
                        "severity": "high" if length > 100 else "medium",
                    })

        # 2. 高圈复杂度 (>10)
        for func in analysis.functions:
            if func.complexity > 10:
                smells.append({
                    "type": "high_complexity", "name": func.name, "line": func.lineno,
                    "complexity": func.complexity, "severity": "high" if func.complexity > 20 else "medium",
                })

        for cls in analysis.classes:
            for method in cls.methods:
                if method.complexity > 10:
                    smells.append({
                        "type": "high_complexity", "name": f"{cls.name}.{method.name}",
                        "line": method.lineno, "complexity": method.complexity,
                        "severity": "high" if method.complexity > 20 else "medium",
                    })

        # 3. 过多参数 (>5)
        for func in analysis.functions:
            if len(func.args) > 5:
                smells.append({
                    "type": "too_many_params", "name": func.name, "line": func.lineno,
                    "count": len(func.args), "severity": "medium",
                })

        # 4. God Class (方法数 > 15)
        for cls in analysis.classes:
            if len(cls.methods) > 15:
                smells.append({
                    "type": "god_class", "name": cls.name, "line": cls.lineno,
                    "method_count": len(cls.methods), "severity": "high",
                })

        # 5. 无docstring的公共方法
        for cls in analysis.classes:
            for method in cls.methods:
                if not method.name.startswith("_") and not method.docstring:
                    smells.append({
                        "type": "missing_docstring", "name": f"{cls.name}.{method.name}",
                        "line": method.lineno, "severity": "low",
                    })

        # 6. 类型不安全 - 检查bare except
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                smells.append({
                    "type": "bare_except", "line": node.lineno, "severity": "medium",
                })

        # 7. 魔法数字
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                if node.value not in (0, 1, -1, 2, 10, 100) and not isinstance(node.value, bool):
                    # 排除赋值语句右侧
                    pass  # 完整实现需要parent检查

        return smells

    def _get_name(self, node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        if isinstance(node, ast.Call):
            return self._get_name(node.func)
        return ""


class JavaScriptAnalyzer:
    """基于正则的JavaScript/TypeScript分析器（轻量级，不依赖Node）."""

    def analyze_file(self, file_path: str) -> FileAnalysis:
        path = Path(file_path)
        content = path.read_text(encoding="utf-8", errors="replace")
        ext = path.suffix.lower()
        language = "typescript" if ext in (".ts", ".tsx") else "javascript"

        result = FileAnalysis(
            path=str(path), language=language,
            size=len(content), lines=len(content.splitlines()),
        )

        result.imports = self._extract_imports(content)
        result.functions = self._extract_functions(content)
        result.classes = self._extract_classes(content)
        result.smells = self._detect_js_smells(content, result)
        result.complexity = sum(f.complexity for f in result.functions)

        return result

    def _extract_imports(self, content: str) -> list[ImportInfo]:
        imports: list[ImportInfo] = []
        # ES6 import
        for m in re.finditer(r'import\s+.*?from\s+["\']([^"\']+)["\']', content):
            lineno = content[:m.start()].count("\n") + 1
            imports.append(ImportInfo(module=m.group(1), is_from=True, lineno=lineno))
        # require
        for m in re.finditer(r'require\s*\(\s*["\']([^"\']+)["\']\s*\)', content):
            lineno = content[:m.start()].count("\n") + 1
            imports.append(ImportInfo(module=m.group(1), lineno=lineno))
        return imports

    def _extract_functions(self, content: str) -> list[FunctionInfo]:
        functions: list[FunctionInfo] = []
        patterns = [
            r'(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)',
            r'(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>',
            r'(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?function\s*\(([^)]*)\)',
        ]
        for pattern in patterns:
            for m in re.finditer(pattern, content):
                name = m.group(1)
                args = [a.strip() for a in m.group(2).split(",") if a.strip()]
                lineno = content[:m.start()].count("\n") + 1
                functions.append(FunctionInfo(
                    name=name, lineno=lineno, end_lineno=lineno + 20,
                    args=args, complexity=1,
                ))
        return functions

    def _extract_classes(self, content: str) -> list[ClassInfo]:
        classes: list[ClassInfo] = []
        for m in re.finditer(r'class\s+(\w+)(?:\s+extends\s+(\w+))?\s*\{', content):
            name = m.group(1)
            bases = [m.group(2)] if m.group(2) else []
            lineno = content[:m.start()].count("\n") + 1
            classes.append(ClassInfo(name=name, lineno=lineno, end_lineno=lineno + 100, bases=bases))
        return classes

    def _detect_js_smells(self, content: str, analysis: FileAnalysis) -> list[dict[str, Any]]:
        smells: list[dict[str, Any]] = []
        # 检测var使用
        for m in re.finditer(r'\bvar\s+\w+', content):
            lineno = content[:m.start()].count("\n") + 1
            smells.append({"type": "var_usage", "line": lineno, "severity": "low", "suggestion": "使用let/const代替var"})
        # 检测==替代===
        for m in re.finditer(r'[^!=<>]==[^=]', content):
            lineno = content[:m.start()].count("\n") + 1
            smells.append({"type": "loose_equality", "line": lineno, "severity": "medium", "suggestion": "使用===替代=="})
        # 检测console.log
        for m in re.finditer(r'console\.\w+\(', content):
            lineno = content[:m.start()].count("\n") + 1
            smells.append({"type": "console_usage", "line": lineno, "severity": "low"})
        return smells


class CallGraphBuilder:
    """构建函数调用图."""

    def build(self, analyses: list[FileAnalysis]) -> dict[str, list[str]]:
        """构建跨文件的函数调用图."""
        graph: dict[str, list[str]] = {}

        # 收集所有已知的函数/方法定义
        known_funcs: dict[str, str] = {}  # name -> file_path
        for fa in analyses:
            for f in fa.functions:
                key = f"{Path(fa.path).stem}.{f.name}"
                known_funcs[key] = fa.path
            for c in fa.classes:
                for m in c.methods:
                    key = f"{Path(fa.path).stem}.{c.name}.{m.name}"
                    known_funcs[key] = fa.path

        # 构建调用图
        for fa in analyses:
            for f in fa.functions:
                caller_key = f"{Path(fa.path).stem}.{f.name}"
                graph[caller_key] = []
                for call in f.calls:
                    # 尝试在已知函数中匹配
                    for func_key, func_path in known_funcs.items():
                        if func_key.endswith(f".{call}") or func_key == call:
                            graph[caller_key].append(func_key)
                            break

            for c in fa.classes:
                for m in c.methods:
                    caller_key = f"{Path(fa.path).stem}.{c.name}.{m.name}"
                    graph[caller_key] = []
                    for call in m.calls:
                        for func_key, func_path in known_funcs.items():
                            if func_key.endswith(f".{call}") or func_key == call:
                                graph[caller_key].append(func_key)
                                break

        return graph


class StaticAnalysisEngine:
    """静态分析引擎 - 统一入口."""

    def __init__(self) -> None:
        self._analyzers = {
            "python": PythonASTAnalyzer(),
            "javascript": JavaScriptAnalyzer(),
            "typescript": JavaScriptAnalyzer(),
        }
        self._call_graph = CallGraphBuilder()

    def analyze_directory(self, directory: str, ignore_patterns: list[str] | None = None) -> dict[str, Any]:
        """分析整个目录."""
        root = Path(directory)
        ignore = set(ignore_patterns or ["node_modules", "__pycache__", ".git", "venv", ".venv", "dist", "build"])

        files: list[FileAnalysis] = []
        languages: dict[str, int] = {}
        all_smells: list[dict[str, Any]] = []
        complexity_map: dict[str, int] = {}

        for path in sorted(root.rglob("*")):
            # 跳过忽略目录
            if any(ig in path.parts for ig in ignore):
                continue
            if not path.is_file():
                continue

            ext = path.suffix.lower()
            lang = SUPPORTED_EXTENSIONS.get(ext)
            if not lang:
                continue

            analyzer = self._analyzers.get(lang)
            if not analyzer:
                continue

            try:
                analysis = analyzer.analyze_file(str(path))
                files.append(analysis)
                languages[lang] = languages.get(lang, 0) + 1

                for smell in analysis.smells:
                    smell["file"] = str(path.relative_to(root))
                    all_smells.append(smell)

                complexity_map[str(path.relative_to(root))] = analysis.complexity

            except Exception as e:
                logger.warning("分析文件失败 %s: %s", path, e)

        # 构建调用图
        dep_graph = self._call_graph.build(files)

        # 找出复杂度热点
        hotspots = sorted(complexity_map.items(), key=lambda x: x[1], reverse=True)[:10]

        return {
            "total_files": len(files),
            "languages": languages,
            "file_details": [f.to_dict() for f in files],
            "dependency_graph": dep_graph,
            "code_smells": all_smells,
            "complexity_hotspots": [{"file": f, "complexity": c} for f, c in hotspots],
            "total_smells": len(all_smells),
            "high_severity_smells": len([s for s in all_smells if s.get("severity") == "high"]),
        }

    def analyze_file(self, file_path: str) -> dict[str, Any]:
        """分析单个文件."""
        ext = Path(file_path).suffix.lower()
        lang = SUPPORTED_EXTENSIONS.get(ext, "unknown")
        analyzer = self._analyzers.get(lang)
        if not analyzer:
            return {"error": f"不支持的语言: {lang}"}
        analysis = analyzer.analyze_file(file_path)
        return analysis.to_dict()
