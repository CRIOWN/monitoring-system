"""从 Java 堆栈定位本地源码片段（可选、默认关闭）。

打开后只读本机已有目录，不 clone、不把整仓塞给模型。
找不到文件或未配置 service 时只打 warning，分析照常进行。
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol

logger = logging.getLogger(__name__)

# at com.example.foo.Bar.baz(Bar.java:88)
# 可选模块前缀：at java.base/java.lang.String.trim(String.java:1)
_FRAME_RE = re.compile(
    r"at (?:[\w.-]+/)?"
    r"((?:[\w$]+\.)+[\w$]+)"
    r"\.([\w$<>]+)"
    r"\(([\w.$]+\.java):(\d+)\)"
)

# 明显的第三方 / JDK 包，读它们没有业务价值。
_SKIP_PREFIXES = (
    "java.",
    "javax.",
    "jakarta.",
    "org.springframework.",
    "org.apache.",
)


@dataclass(frozen=True)
class JavaStackFrame:
    class_name: str
    method: str
    file_name: str
    line_no: int


@dataclass(frozen=True)
class CodeLookupConfig:
    """服务名 → 源码根目录。enabled=false 时 lookup 直接返回空串。"""

    enabled: bool = False
    context_lines: int = 20
    max_frames: int = 5
    max_chars: int = 8000
    # 一个服务可以对应多个模块根。旧的 YAML 仍是一个字符串。
    services: dict[str, str | list[str]] = field(default_factory=dict)


class CodeLookupPort(Protocol):
    """以后若改成 git clone，仍实现这个方法即可。"""

    def lookup(self, log_text: str, service: Optional[str]) -> str: ...


def parse_java_frames(text: str) -> list[JavaStackFrame]:
    """抽出业务侧 Java 堆栈帧，跳过 JDK / Spring / Apache。"""
    frames: list[JavaStackFrame] = []
    seen: set[tuple[str, int]] = set()
    for match in _FRAME_RE.finditer(text or ""):
        class_name, method, file_name, line_raw = match.groups()
        if _is_skipped_package(class_name):
            continue
        line_no = int(line_raw)
        key = (class_name, line_no)
        if key in seen:
            continue
        seen.add(key)
        frames.append(
            JavaStackFrame(
                class_name=class_name,
                method=method,
                file_name=file_name,
                line_no=line_no,
            )
        )
    return frames


def load_code_lookup_config(path: str | Path, *, enabled: bool) -> CodeLookupConfig:
    """读 code_sources.yml。路径相对 YAML 所在目录解析，避免受启动 cwd 影响。"""
    config_path = Path(path)
    if not config_path.is_file():
        logger.warning("code lookup config missing path=%s", config_path)
        return CodeLookupConfig(enabled=enabled)

    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - 依赖在 pyproject 里声明
        raise RuntimeError("PyYAML is required to load CODE_LOOKUP_CONFIG") from exc

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    raw_services = payload.get("services") or {}
    services: dict[str, str] = {}
    for name, root in raw_services.items():
        if not name or not root:
            continue
        # 相对路径按 YAML 文件所在目录展开。
        resolved = Path(str(root))
        if not resolved.is_absolute():
            resolved = (config_path.parent / resolved).resolve()
        services[str(name)] = str(resolved)

    return CodeLookupConfig(
        enabled=enabled,
        context_lines=int(payload.get("context_lines", 20)),
        max_frames=int(payload.get("max_frames", 5)),
        max_chars=int(payload.get("max_chars", 8000)),
        services=services,
    )


def code_lookup_config_from_env() -> CodeLookupConfig:
    enabled = _env_flag("CODE_LOOKUP_ENABLED")
    # 默认指向 agent/ 目录下的示例映射，启动时 cwd 通常就是 agent/
    path = os.environ.get("CODE_LOOKUP_CONFIG", "code_sources.yml").strip() or "code_sources.yml"
    if not enabled:
        return CodeLookupConfig(enabled=False)
    return load_code_lookup_config(path, enabled=True)


class LocalJavaCodeLookup:
    """按 service 找到本地模块根，读堆栈命中文件的前后若干行。"""

    def __init__(self, config: CodeLookupConfig):
        self._config = config

    def lookup(self, log_text: str, service: Optional[str]) -> str:
        if not self._config.enabled:
            return ""

        frames = parse_java_frames(log_text)[: self._config.max_frames]
        if not frames:
            return ""

        service_name = (service or "").strip()
        roots = _roots_for(self._config.services.get(service_name))
        if not roots:
            logger.warning(
                "code lookup skipped: service not mapped service=%s",
                service_name or "(empty)",
            )
            return ""

        blocks: list[str] = []
        used = 0
        for frame in frames:
            snippet = ""
            # 前面的目录没有这个文件时不打日志，最后一个仍没有再 warning。
            for index, root in enumerate(roots):
                snippet = self._read_frame(root, frame, warn_missing=index == len(roots) - 1)
                if snippet:
                    break
            if not snippet:
                continue
            blocks.append(snippet)
            used += len(snippet)
            if used >= self._config.max_chars:
                break

        if not blocks:
            return ""

        body = "\n\n".join(blocks)
        if len(body) > self._config.max_chars:
            body = body[: self._config.max_chars]
        return "## Source snippets\n" + body


    def _read_frame(self, service_root: Path, frame: JavaStackFrame, *, warn_missing: bool = True) -> str:
        """在 src/main/java 找不到时再试 src/test/java。路径必须落在服务根内。"""
        rel_java = _java_relative_path(frame)
        for kind in ("main", "test"):
            candidate = (service_root / "src" / kind / "java" / rel_java).resolve()
            if not _is_inside(service_root.resolve(), candidate):
                logger.warning(
                    "code lookup rejected path escape class=%s path=%s",
                    frame.class_name,
                    candidate,
                )
                return ""
            if not candidate.is_file():
                continue
            excerpt = _excerpt(candidate, frame.line_no, self._config.context_lines)
            if excerpt is None:
                logger.warning(
                    "code lookup line out of range class=%s line=%s file=%s",
                    frame.class_name,
                    frame.line_no,
                    candidate,
                )
                return ""
            rel_display = candidate.relative_to(service_root.resolve()).as_posix()
            header = f"### {frame.class_name}.{frame.method} ({rel_display}:{frame.line_no})"
            return header + "\n" + excerpt

        if warn_missing:
            logger.warning(
                "code lookup file not found class=%s file=%s root=%s",
                frame.class_name,
                frame.file_name,
                service_root,
            )
        return ""


def _roots_for(raw: str | list[str] | None) -> list[Path]:
    """字符串是一个模块根，列表是按顺序尝试的多个模块根。"""
    if raw is None:
        return []
    values = [raw] if isinstance(raw, str) else list(raw)
    roots: list[Path] = []
    for item in values:
        text = str(item).strip()
        if text:
            roots.append(Path(text))
    return roots


def _java_relative_path(frame: JavaStackFrame) -> Path:
    """com.example.foo.Bar + Bar.java → com/example/foo/Bar.java。"""
    package_parts = frame.class_name.split(".")[:-1]
    return Path(*package_parts) / frame.file_name if package_parts else Path(frame.file_name)


def _excerpt(path: Path, line_no: int, context_lines: int) -> Optional[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        logger.warning("code lookup read failed path=%s err=%s", path, exc)
        return None
    if line_no < 1 or line_no > len(lines):
        return None
    start = max(1, line_no - context_lines)
    end = min(len(lines), line_no + context_lines)
    rendered: list[str] = []
    for index in range(start, end + 1):
        marker = ">" if index == line_no else " "
        rendered.append(f"{marker}{index:5d}| {lines[index - 1]}")
    return "\n".join(rendered)


def _is_inside(root: Path, candidate: Path) -> bool:
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        return False


def _is_skipped_package(class_name: str) -> bool:
    return any(class_name.startswith(prefix) for prefix in _SKIP_PREFIXES)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}
