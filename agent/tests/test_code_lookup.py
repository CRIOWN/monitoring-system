"""从 Java 堆栈定位本地源码片段。"""

from pathlib import Path

from log_agent.code_lookup import CodeLookupConfig, LocalJavaCodeLookup, load_code_lookup_config, parse_java_frames


def test_parse_java_frames_skips_jdk_and_spring():
    text = """
java.lang.NullPointerException
    at java.base/java.lang.String.trim(String.java:1)
    at org.springframework.web.servlet.DispatcherServlet.doDispatch(DispatcherServlet.java:2)
    at com.example.foo.OrderService.place(OrderService.java:88)
    at com.example.foo.OrderController.create(OrderController.java:12)
"""
    frames = parse_java_frames(text)
    classes = [f.class_name for f in frames]
    assert classes == ["com.example.foo.OrderService", "com.example.foo.OrderController"]
    assert frames[0].line_no == 88


def test_lookup_disabled_returns_empty(tmp_path: Path):
    java = tmp_path / "src/main/java/com/example/foo/OrderService.java"
    java.parent.mkdir(parents=True)
    java.write_text("class OrderService {\n    void place() {}\n}\n", encoding="utf-8")
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=False,
            context_lines=5,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    snippet = lookup.lookup("at com.example.foo.OrderService.place(OrderService.java:1)", "example-service")
    assert snippet == ""


def test_lookup_reads_context_around_line(tmp_path: Path):
    lines = [f"line-{i}" for i in range(1, 21)]
    java = tmp_path / "src/main/java/com/example/foo/OrderService.java"
    java.parent.mkdir(parents=True)
    java.write_text("\n".join(lines) + "\n", encoding="utf-8")
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=2,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    log = "at com.example.foo.OrderService.place(OrderService.java:10)"
    snippet = lookup.lookup(log, "example-service")
    assert "OrderService.java:10" in snippet
    assert "line-10" in snippet
    assert "line-8" in snippet
    assert "line-12" in snippet
    # line-10 含有子串 line-1，所以按带行号的摘录格式断言窗口边界
    assert "    1|" not in snippet
    assert "    7|" not in snippet
    assert "    8|" in snippet
    assert "   12|" in snippet
    assert "   13|" not in snippet


def test_lookup_tries_the_next_module_root(tmp_path: Path):
    missed = tmp_path / "missing-module"
    missed.mkdir()
    hit = tmp_path / "common"
    java = hit / "src/main/java/com/example/foo/OrderService.java"
    java.parent.mkdir(parents=True)
    java.write_text("line-1\nline-2\n", encoding="utf-8")
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=1,
            max_frames=5,
            max_chars=8000,
            services={"example-service": [str(missed), str(hit)]},
        )
    )
    snippet = lookup.lookup("at com.example.foo.OrderService.place(OrderService.java:2)", "example-service")
    assert "line-2" in snippet
    assert "OrderService.java:2" in snippet


def test_lookup_missing_file_returns_empty(tmp_path: Path):
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=2,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    snippet = lookup.lookup("at com.example.foo.Missing.x(Missing.java:1)", "example-service")
    assert snippet == ""


def test_lookup_rejects_path_escape(tmp_path: Path):
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=2,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    # 伪造一个会指向根外的类名不应读到服务根之外的文件
    snippet = lookup.lookup("at Escape.x(Escape.java:1)", "example-service")
    assert snippet == ""


def test_load_config_resolves_relative_service_roots(tmp_path: Path):
    module = tmp_path / "mod"
    module.mkdir()
    yaml_path = tmp_path / "code_sources.yml"
    yaml_path.write_text(
        "context_lines: 3\nmax_frames: 2\nmax_chars: 100\nservices:\n  example-service: ./mod\n",
        encoding="utf-8",
    )
    config = load_code_lookup_config(yaml_path, enabled=True)
    assert config.enabled is True
    assert config.context_lines == 3
    assert config.max_frames == 2
    assert Path(config.services["example-service"]) == module.resolve()
