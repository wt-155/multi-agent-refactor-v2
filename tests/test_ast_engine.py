"""AST静态分析引擎测试."""

import pytest
import tempfile
import os
from pathlib import Path

from multi_agent_refactor.analysis.ast_engine import (
    StaticAnalysisEngine, PythonASTAnalyzer, JavaScriptAnalyzer, CallGraphBuilder,
)


@pytest.fixture
def sample_python_file(tmp_path):
    """创建示例Python文件."""
    code = '''"""示例模块."""

import os
import sys
from pathlib import Path


class UserService:
    """用户服务类."""

    def __init__(self):
        self.users = []

    def create_user(self, name, email):
        """创建用户."""
        if not name:
            raise ValueError("Name required")
        if not email:
            raise ValueError("Email required")
        user = {"name": name, "email": email}
        self.users.append(user)
        return user

    def find_user(self, name):
        """查找用户."""
        for u in self.users:
            if u["name"] == name:
                return u
        return None

    def complex_method(self, data, mode, flag, extra1, extra2, extra3):
        """过长方法示例."""
        result = []
        for item in data:
            if mode == "a":
                if flag:
                    if extra1:
                        if extra2:
                            if extra3:
                                result.append(item)
        return result


def helper_function(x, y):
    """辅助函数."""
    return x + y


GLOBAL_VAR = 42
'''
    path = tmp_path / "sample.py"
    path.write_text(code, encoding="utf-8")
    return str(path)


@pytest.fixture
def sample_js_file(tmp_path):
    """创建示例JS文件."""
    code = '''import React from 'react';
import axios from 'axios';

const fetchUser = async (id) => {
    const response = await axios.get(`/api/users/${id}`);
    return response.data;
};

class UserComponent extends React.Component {
    constructor(props) {
        super(props);
        this.state = { user: null };
    }

    render() {
        return null;
    }
}

var oldStyle = true;
if (oldStyle == true) {
    console.log("warning");
}
'''
    path = tmp_path / "sample.js"
    path.write_text(code, encoding="utf-8")
    return str(path)


class TestPythonAnalyzer:
    """Python AST分析器测试."""

    def test_analyze_file_returns_analysis(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        assert result.language == "python"
        assert result.path == sample_python_file
        assert result.lines > 0
        assert result.size > 0

    def test_extract_imports(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        modules = [i.module for i in result.imports]
        assert "os" in modules
        assert "sys" in modules
        assert "pathlib" in modules

    def test_extract_classes(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        assert len(result.classes) == 1
        cls = result.classes[0]
        assert cls.name == "UserService"
        assert len(cls.methods) >= 3
        assert cls.docstring != ""

    def test_extract_functions(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        func_names = [f.name for f in result.functions]
        assert "helper_function" in func_names

    def test_detect_too_many_params(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        # complex_method在class内部，检查class methods的params
        all_methods_args = []
        for cls in result.classes:
            for method in cls.methods:
                all_methods_args.append((method.name, len(method.args)))
        # complex_method应有6个参数(排除self)
        assert any(name == "complex_method" and count >= 5 for name, count in all_methods_args)

    def test_complexity_calculation(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        assert result.complexity > 0
        # complex_method should have high complexity
        for cls in result.classes:
            for method in cls.methods:
                if method.name == "complex_method":
                    assert method.complexity >= 5

    def test_global_variables(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        assert "GLOBAL_VAR" in result.global_variables

    def test_missing_docstring_detection(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)

        # __init__ 以 _ 开头，被跳过；其他公开方法都有docstring
        missing_docs = [s for s in result.smells if s["type"] == "missing_docstring"]
        # 当前fixture中所有公开方法都有docstring，所以应为0
        assert len(missing_docs) == 0

    def test_syntax_error_handling(self, tmp_path):
        bad_file = tmp_path / "bad.py"
        bad_file.write_text("def f(\n  broken", encoding="utf-8")

        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(str(bad_file))

        assert any(s["type"] == "syntax_error" for s in result.smells)

    def test_to_dict(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        result = analyzer.analyze_file(sample_python_file)
        d = result.to_dict()

        assert "path" in d
        assert "imports" in d
        assert "classes" in d
        assert "functions" in d
        assert "complexity" in d


class TestJavaScriptAnalyzer:
    """JavaScript分析器测试."""

    def test_analyze_js_file(self, sample_js_file):
        analyzer = JavaScriptAnalyzer()
        result = analyzer.analyze_file(sample_js_file)

        assert result.language == "javascript"
        assert result.lines > 0

    def test_extract_js_imports(self, sample_js_file):
        analyzer = JavaScriptAnalyzer()
        result = analyzer.analyze_file(sample_js_file)

        modules = [i.module for i in result.imports]
        assert "react" in modules
        assert "axios" in modules

    def test_extract_js_functions(self, sample_js_file):
        analyzer = JavaScriptAnalyzer()
        result = analyzer.analyze_file(sample_js_file)

        func_names = [f.name for f in result.functions]
        assert "fetchUser" in func_names

    def test_detect_js_smells(self, sample_js_file):
        analyzer = JavaScriptAnalyzer()
        result = analyzer.analyze_file(sample_js_file)

        smell_types = [s["type"] for s in result.smells]
        assert "var_usage" in smell_types
        assert "loose_equality" in smell_types
        assert "console_usage" in smell_types


class TestCallGraphBuilder:
    """调用图构建测试."""

    def test_build_call_graph(self, sample_python_file):
        analyzer = PythonASTAnalyzer()
        analysis = analyzer.analyze_file(sample_python_file)
        builder = CallGraphBuilder()
        graph = builder.build([analysis])

        assert isinstance(graph, dict)
        assert len(graph) > 0


class TestStaticAnalysisEngine:
    """静态分析引擎集成测试."""

    def test_analyze_directory(self, tmp_path):
        # 创建多个文件
        (tmp_path / "a.py").write_text("def foo(): pass\n", encoding="utf-8")
        (tmp_path / "b.py").write_text("class Bar:\n    def method(self): pass\n", encoding="utf-8")
        (tmp_path / "c.js").write_text("function hello() { return 1; }\n", encoding="utf-8")
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "cache.pyc").write_bytes(b"fake")

        engine = StaticAnalysisEngine()
        result = engine.analyze_directory(str(tmp_path))

        assert result["total_files"] == 3  # a.py, b.py, c.js (not cache)
        assert "python" in result["languages"]
        assert "javascript" in result["languages"]
        assert result["languages"]["python"] == 2

    def test_analyze_directory_with_ignore(self, tmp_path):
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "main.py").write_text("x = 1\n", encoding="utf-8")
        (tmp_path / "venv").mkdir()
        (tmp_path / "venv" / "lib.py").write_text("y = 2\n", encoding="utf-8")

        engine = StaticAnalysisEngine()
        result = engine.analyze_directory(str(tmp_path))

        assert result["total_files"] == 1  # venv should be ignored

    def test_analyze_single_file(self, sample_python_file):
        engine = StaticAnalysisEngine()
        result = engine.analyze_file(sample_python_file)

        assert "imports" in result
        assert "classes" in result
        assert "complexity" in result

    def test_unsupported_file_type(self, tmp_path):
        txt_file = tmp_path / "readme.txt"
        txt_file.write_text("hello", encoding="utf-8")

        engine = StaticAnalysisEngine()
        result = engine.analyze_directory(str(tmp_path))

        assert result["total_files"] == 0
