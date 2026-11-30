"""日志监控操作台。只调 agent HTTP，不直连 Loki。"""

from __future__ import annotations

import os
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from log_agent.ui.client import AgentClient, AgentError
from log_agent.ui.prefs import (
    COLUMN_WIDTHS,
    LOG_COLUMNS,
    default_prefs_path,
    load_visible_columns,
    normalize_visible_columns,
    save_visible_columns,
)

WINDOWS = ("15m", "1h", "6h")
WARN_BURST = 30
LEVELS = ("全部", "ERROR", "WARN")
QUERY_SPANS = ("15m", "1h", "6h", "24h", "7d", "自定义")
LIMIT_CHOICES = ("20", "50", "100", "200", "500", "自定义")
ALERT_SPANS = ("24h", "7d", "30d", "全部", "自定义")
SECTIONS = ("日志查询", "AI 分析", "自动告警")
_LEVEL_COLORS = {
    "ERROR": "background-color: #fee4e2; color: #b42318",
    "WARN": "background-color: #fef0c7; color: #b54708",
    "INFO": "background-color: #e0f2fe; color: #026aa2",
    "DEBUG": "background-color: #f2f4f7; color: #344054",
    "TRACE": "background-color: #f2f4f7; color: #344054",
}


def main() -> None:
    st.set_page_config(page_title="日志监控", layout="wide")
    _inject_style()
    _init_state()
    client = AgentClient(st.session_state.agent_base_url)
    _sidebar(client)
    if st.session_state.page == "总览":
        _page_overview(client)
    elif st.session_state.page == "配置":
        _page_settings(client)
    else:
        _page_project(client)


def _inject_style() -> None:
    """把导航和页签从单选圆点换成通栏按钮。当前项用主色，其余是描边框。"""
    st.markdown(
        """
        <style>
        section[data-testid="stSidebar"] .stButton button,
        div[class*="st-key-section_nav"] .stButton button {
            border-radius: 10px;
            min-height: 2.6rem;
            white-space: normal;
            height: auto;
        }
        section[data-testid="stSidebar"] .stButton button {
            justify-content: flex-start;
            text-align: left;
            padding: 0.55rem 0.85rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _init_state() -> None:
    st.session_state.setdefault("agent_base_url", os.environ.get("AGENT_BASE_URL", "http://127.0.0.1:8088"))
    st.session_state.setdefault("nav", "总览")
    st.session_state.setdefault("project", "")
    st.session_state.setdefault("window", "15m")
    st.session_state.setdefault("project_section", "日志查询")
    pending = st.session_state.pop("pending_page", None)
    if pending:
        st.session_state.nav = pending
    pending_section = st.session_state.pop("pending_section", None)
    if pending_section in ("日志查询", "AI 分析", "自动告警"):
        st.session_state.project_section = pending_section
    carried = st.session_state.pop("pending_log_text", None)
    if carried is not None:
        st.session_state.analyze_log_text = carried


def _sidebar(client: AgentClient) -> None:
    with st.sidebar:
        st.header("日志监控")
        st.session_state.agent_base_url = st.text_input("Agent 地址", st.session_state.agent_base_url).strip()
        client.base_url = st.session_state.agent_base_url
        _show_health(AgentClient(client.base_url))
        projects, error = _project_names(client)
        if error:
            st.error(error)
        label_to_project = {"总览": "", "配置": ""}
        for name in projects:
            label_to_project[_nav_label(name)] = name
        options = list(label_to_project)
        if st.session_state.nav not in options:
            st.session_state.nav = "总览"
        for label in options:
            selected = label == st.session_state.nav
            if st.button(
                label,
                key=f"nav_{label}",
                type="primary" if selected else "secondary",
                width="stretch",
            ):
                st.session_state.nav = label
                st.rerun()
        selected = st.session_state.nav
        if selected == "总览":
            st.session_state.page = "总览"
        elif selected == "配置":
            st.session_state.page = "配置"
        else:
            st.session_state.page = "项目"
        st.session_state.project = label_to_project[selected]


def _show_health(client: AgentClient) -> None:
    try:
        body = client.health()
        if body.get("status") == "ok":
            st.success("agent 正常")
        else:
            st.warning(f"agent 返回：{body}")
    except AgentError as exc:
        st.error(str(exc))


def _page_overview(client: AgentClient) -> None:
    st.title("项目总览")
    st.caption("ERROR 大于 0，或 5 分钟口径下 WARN 超过 30，会标成需要看。计数来自 Loki，不是把日志拉到页面上再数。")
    st.radio("时间窗", WINDOWS, horizontal=True, key="window")
    if st.button("刷新", type="primary"):
        st.session_state.pop("overview", None)
        st.session_state.pop("labels_cache", None)
        st.rerun()
    overview, error = _load_overview(client)
    if error:
        st.error(error)
        return

    items = overview.get("items") or []
    if not items:
        st.info("这段时间 Loki 里没有 project 标签。确认采集端已经打上 project。")
        return

    error_projects = sum(1 for item in items if int(item.get("error_count") or 0) > 0)
    warn_projects = sum(1 for item in items if int(item.get("warn_count") or 0) > WARN_BURST)
    c1, c2, c3 = st.columns(3)
    c1.metric("项目数", len(items))
    c2.metric("有 ERROR 的项目", error_projects)
    c3.metric("WARN 偏多的项目", warn_projects)

    rows = []
    for item in items:
        errors = int(item.get("error_count") or 0)
        warns = int(item.get("warn_count") or 0)
        rows.append(
            {
                "状态": _status(errors, warns),
                "项目": item.get("project") or "",
                "ERROR": errors,
                "WARN": warns,
            }
        )
    # 只给状态列上色，数值列保持原样，方便和右侧计数对照。
    st.dataframe(_color_status(rows), use_container_width=True, hide_index=True)

    names = [row["项目"] for row in rows if row["项目"]]
    chosen = st.selectbox("打开项目", names)
    if st.button("查看这个项目的日志"):
        st.session_state.project = chosen
        st.session_state.pending_page = _nav_label(chosen)
        st.rerun()


def _page_project(client: AgentClient) -> None:
    project = st.session_state.project
    if not project:
        st.info("先在左侧选一个项目。")
        return
    st.title(project)
    section = _section_switch()
    if section == "自动告警":
        _project_alerts(client, project)
        return

    start, end = _query_time_controls()
    labels = _load_labels(client, project, start, end)
    if labels is None:
        return
    environment = _choose("环境", ["全部", *(labels.get("environments") or [])], "filter_environment", "全部")
    service = _choose("服务", ["全部", *(labels.get("services") or [])], "filter_service", "全部")
    host = _choose("主机", ["全部", *(labels.get("hosts") or [])], "filter_host", "全部")
    level = _choose("级别", list(LEVELS), "filter_level", "ERROR")
    limit = _limit_control()
    keyword = st.text_input("关键字", key="filter_keyword")
    trace_id = st.text_input("trace_id", key="filter_trace_id")
    body = _query_body(
        project,
        start,
        end,
        environment,
        service,
        host,
        level,
        keyword,
        trace_id,
        limit,
    )
    if section == "日志查询":
        if st.button("查询日志", type="primary"):
            _run_query(client, project, body)
        _render_query_results(project)
        return
    st.session_state.setdefault("analyze_question", "这是什么问题，先看哪里")
    log_text = st.text_area("或者直接粘贴日志", height=120, key="analyze_log_text")
    question = st.text_input("分析时想问的问题", key="analyze_question")
    if st.button("分析", type="primary"):
        _run_analyze(client, body, log_text, question)


def _page_settings(client: AgentClient) -> None:
    st.title("配置")
    _llm_settings_section(client)
    st.divider()
    _code_lookup_section(client)
    st.divider()
    _mail_section(client)


def _llm_settings_section(client: AgentClient) -> None:
    """改模型地址、密钥和模型名。密钥留空表示不覆盖已经保存的。"""
    st.subheader("模型接口")
    st.caption("这里改的是 AI 分析用的接口。保存后下一次分析立刻使用，不用重启。密钥留空表示沿用已有的。")
    if st.session_state.pop("clear_llm_key", False):
        st.session_state.llm_api_key_input = ""
    if not st.session_state.get("llm_form_loaded"):
        try:
            current = client.llm_settings()
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.llm_base_url = current.get("base_url") or ""
        st.session_state.llm_model = current.get("model") or ""
        st.session_state.llm_timeout = _clamp_timeout(current.get("timeout_seconds"))
        st.session_state.llm_key_set = bool(current.get("api_key_set"))
        st.session_state.llm_source = current.get("source") or "none"
        st.session_state.llm_form_loaded = True
    if st.session_state.pop("llm_saved_ok", False):
        st.success("已保存。下一次分析会用这份配置。")
    source = st.session_state.get("llm_source")
    if source == "file":
        st.caption("密钥已经保存在本机。这一栏留空不会覆盖。")
    elif source == "env" and st.session_state.get("llm_key_set"):
        st.caption("当前密钥来自启动服务时的环境变量。留空再保存，会沿用那个密钥。")
    base_url = st.text_input("API 地址", key="llm_base_url")
    api_key = st.text_input("API 密钥", type="password", key="llm_api_key_input")
    model = st.text_input("模型名", key="llm_model")
    timeout = st.number_input("超时秒数", min_value=1.0, max_value=300.0, step=1.0, key="llm_timeout")
    if st.button("保存", type="primary"):
        try:
            saved = client.save_llm_settings(
                {
                    "base_url": base_url.strip(),
                    "model": model.strip(),
                    "timeout_seconds": float(timeout),
                    "api_key": api_key,
                }
            )
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.llm_key_set = bool(saved.get("api_key_set"))
        st.session_state.llm_source = saved.get("source") or "file"
        st.session_state.llm_form_loaded = True
        st.session_state.clear_llm_key = True
        st.session_state.llm_saved_ok = True
        st.rerun()


def _code_lookup_section(client: AgentClient) -> None:
    """开关和源码目录都写进数据库。同一服务可以有多行，对应多个模块。"""
    st.subheader("源码查找")
    st.caption("打开后，日志里出现 Java 堆栈才会按服务名去这些目录里取前后 20 行。找不到文件不影响分析。")
    if not st.session_state.get("code_form_loaded"):
        try:
            current = client.code_lookup_settings()
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.code_lookup_enabled = bool(current.get("enabled"))
        st.session_state.code_roots_table = _settings_frame(
            current.get("roots") or [],
            ("service", "root_path"),
        )
        st.session_state.code_form_loaded = True
    if st.session_state.pop("code_saved_ok", False):
        st.success("源码查找已保存。下一次分析会用这份配置。")
    enabled = st.toggle("启用源码查找", key="code_lookup_enabled")
    edited = st.data_editor(
        st.session_state.code_roots_table,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key="code_roots_editor",
        column_config={
            "service": st.column_config.TextColumn("服务", required=True),
            "root_path": st.column_config.TextColumn("源码目录", required=True),
        },
    )
    if st.button("保存源码查找"):
        try:
            client.save_code_lookup_settings(
                {"enabled": bool(enabled), "roots": _editor_rows(edited, ("service", "root_path"))}
            )
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.pop("code_roots_editor", None)
        st.session_state.pop("code_form_loaded", None)
        st.session_state.code_saved_ok = True
        st.rerun()


def _mail_section(client: AgentClient) -> None:
    """项目和收件邮箱。没配的项目分析完成后不发信。"""
    st.subheader("项目邮箱")
    st.caption("分析成功后，按项目把摘要、原因、证据和建议发给这里的邮箱。发信账号用仓库 .env 里的 SMTP，授权码不在这个页面上。")
    if not st.session_state.get("mail_form_loaded"):
        try:
            current = client.mail_settings()
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.mail_table = _settings_frame(
            current.get("items") or [],
            ("project", "address"),
        )
        st.session_state.mail_form_loaded = True
    if st.session_state.pop("mail_saved_ok", False):
        st.success("项目邮箱已保存。")
    edited = st.data_editor(
        st.session_state.mail_table,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key="mail_editor",
        column_config={
            "project": st.column_config.TextColumn("项目", required=True),
            "address": st.column_config.TextColumn("邮箱", required=True),
        },
    )
    if st.button("保存项目邮箱"):
        try:
            client.save_mail_settings({"items": _editor_rows(edited, ("project", "address"))})
        except AgentError as exc:
            st.error(str(exc))
            return
        st.session_state.pop("mail_editor", None)
        st.session_state.pop("mail_form_loaded", None)
        st.session_state.mail_saved_ok = True
        st.rerun()


def _settings_frame(rows: list, columns: tuple[str, str]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    for name in columns:
        if name not in frame.columns:
            frame[name] = ""
    return frame.loc[:, list(columns)].fillna("")


def _editor_rows(frame: pd.DataFrame, columns: tuple[str, str]) -> list[dict]:
    records = frame.fillna("").to_dict(orient="records")
    rows = []
    for record in records:
        item = {name: str(record.get(name) or "").strip() for name in columns}
        if any(item.values()):
            rows.append(item)
    return rows


def _clamp_timeout(value) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        timeout = 60.0
    return min(300.0, max(1.0, timeout))


def _section_switch() -> str:
    """项目内三个功能用一排按钮切换，当前项高亮。点选后写入 session，方便从日志跳到分析。"""
    current = st.session_state.project_section
    with st.container(key="section_nav"):
        columns = st.columns(len(SECTIONS))
        for column, name in zip(columns, SECTIONS):
            with column:
                if st.button(
                    name,
                    key=f"section_{name}",
                    type="primary" if name == current else "secondary",
                    width="stretch",
                ):
                    st.session_state.project_section = name
                    st.rerun()
    return st.session_state.project_section


def _run_query(client: AgentClient, project: str, body: dict) -> None:
    try:
        result = client.query_logs(body)
    except AgentError as exc:
        st.error(str(exc))
        return
    lines = result.get("lines") or []
    bucket = st.session_state.setdefault("query_lines", {})
    bucket[project] = lines
    flags = st.session_state.setdefault("query_truncated", {})
    flags[project] = bool(result.get("truncated"))
    st.session_state.pop(f"log_pick_{project}", None)


def _render_query_results(project: str) -> None:
    """画出上次查询结果。勾选后可以把原文带到 AI 分析，不用再复制。"""
    visible = _column_picker()
    lines = (st.session_state.get("query_lines") or {}).get(project) or []
    if (st.session_state.get("query_truncated") or {}).get(project):
        st.warning(f"只返回了前 {len(lines)} 条，后面还有。可以把条数调大再查。")
    if not lines:
        st.info("还没有查询结果。")
        return
    rows = [_log_row(line) for line in lines]
    frame = pd.DataFrame(rows).loc[:, visible]
    if "等级" in frame.columns:
        styled = frame.style.apply(_paint_level, subset=["等级"])
    else:
        styled = frame
    st.caption("表格可以左右滑动，日志列在最右边。")
    st.dataframe(
        styled,
        hide_index=True,
        column_config=_log_column_config(visible),
        on_select="rerun",
        selection_mode="multi-row",
        key=f"log_pick_{project}",
    )
    picked = _selected_rows(f"log_pick_{project}", len(lines))
    st.caption(f"已选 {len(picked)} 条")
    if st.button("把选中日志带到 AI 分析", type="primary", disabled=not picked):
        chosen = [lines[index] for index in picked]
        st.session_state.pending_log_text = _format_logs_for_analysis(chosen)
        st.session_state.pending_section = "AI 分析"
        st.rerun()


def _column_picker() -> list[str]:
    """显示列选择。先读本机文件，改完立刻写回，刷新页面不会丢。"""
    if "visible_columns" not in st.session_state:
        st.session_state.visible_columns = load_visible_columns(default_prefs_path())
    fixed = st.session_state.pop("visible_columns_fix", None)
    if fixed:
        st.session_state.visible_columns = fixed
    if st.session_state.pop("column_warning", False):
        st.warning("至少留一列，已恢复全部列。")
    st.multiselect("显示列", list(LOG_COLUMNS), key="visible_columns")
    chosen = normalize_visible_columns(st.session_state.visible_columns)
    if not chosen:
        st.session_state.visible_columns_fix = list(LOG_COLUMNS)
        st.session_state.column_warning = True
        st.rerun()
    save_visible_columns(chosen, default_prefs_path())
    return chosen


def _log_column_config(columns: list[str]) -> dict:
    """按像素给列宽。总宽超过页面时，表格自己出横向滚动条。"""
    return {
        name: st.column_config.TextColumn(name, width=COLUMN_WIDTHS.get(name))
        for name in columns
    }


def _log_row(line: dict) -> dict:
    labels = line.get("labels") or {}
    return {
        "时间": line.get("timestamp") or "",
        "等级": line.get("level") or "",
        "服务": line.get("service") or "",
        "环境": line.get("environment") or labels.get("environment") or "",
        "主机": line.get("host") or "",
        "容器": labels.get("container") or "",
        "线程": line.get("thread") or "",
        "logger": line.get("logger") or "",
        "trace": line.get("trace_id") or "",
        "日志": line.get("message") or "",
    }


def _paint_level(column: pd.Series) -> list[str]:
    return [_LEVEL_COLORS.get(str(value), "") for value in column]


def _selected_rows(state_key: str, size: int) -> list[int]:
    state = st.session_state.get(state_key)
    rows = []
    if state is None:
        return rows
    selection = state.get("selection") if isinstance(state, dict) else getattr(state, "selection", None)
    if selection is None:
        return rows
    raw = selection.get("rows") if isinstance(selection, dict) else getattr(selection, "rows", None)
    for index in raw or []:
        if isinstance(index, int) and 0 <= index < size:
            rows.append(index)
    return rows


def _format_logs_for_analysis(lines: list[dict]) -> str:
    """勾选的日志收成一段文本。分析接口只吃 log_text，不吃表格。"""
    blocks = []
    for line in lines:
        head = " ".join(
            part
            for part in (
                line.get("timestamp") or "",
                line.get("level") or "",
                line.get("service") or "",
                line.get("logger") or "",
            )
            if part
        )
        blocks.append(f"{head}\n{line.get('message') or ''}".strip())
    return "\n\n".join(blocks)


def _run_analyze(client: AgentClient, body: dict, log_text: str, question: str) -> None:
    payload = dict(body)
    if log_text.strip():
        payload["log_text"] = log_text.strip()
    if question.strip():
        payload["question"] = question.strip()
    try:
        with st.spinner("正在查日志并分析"):
            report = client.analyze(payload)
    except AgentError as exc:
        st.error(str(exc))
        return
    _show_report(report)


def _project_alerts(client: AgentClient, project: str) -> None:
    st.caption("Grafana 推送后的分析报告保存在本机。可以按时间和关键字查过去的记录，重启后还在。")
    start, end, keyword = _alert_filters()
    try:
        payload = client.alerts(project, start=start, end=end, keyword=keyword or None, limit=200)
    except AgentError as exc:
        st.error(str(exc))
        return
    items = payload.get("items") or []
    st.write(f"共 {len(items)} 条")
    if not items:
        st.info("这个条件下没有告警记录。")
        return
    rows = []
    for item in items:
        report = item.get("report") or {}
        labels = item.get("labels") or {}
        rows.append(
            {
                "时间": item.get("handled_at") or "",
                "标题": item.get("title") or "",
                "服务": labels.get("service") or "",
                "环境": labels.get("environment") or "",
                "主机": labels.get("host") or "",
                "结果": _skip_text(item.get("skipped")),
                "摘要": report.get("summary") or "",
                "疑似原因": report.get("suspected_cause") or "",
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)
    titles = [f"{item.get('handled_at', '')}  {item.get('title', '')}" for item in items]
    picked = st.selectbox("查看完整报告", range(len(items)), format_func=lambda index: titles[index])
    chosen = items[picked]
    labels = chosen.get("labels") or {}
    if labels:
        st.write(
            "标签："
            + "，".join(f"{key}={value}" for key, value in labels.items())
        )
    _show_report(chosen.get("report"), skipped=chosen.get("skipped"))


def _show_report(report: dict | None, skipped: str | None = None) -> None:
    if skipped:
        st.warning(f"这次没有重新分析：{skipped}")
    if not report:
        st.info("没有分析报告。")
        return
    if report.get("llm_skipped"):
        st.info("未调用模型。")
    st.markdown(f"**摘要**  \n{report.get('summary') or ''}")
    st.markdown(f"**疑似原因**  \n{report.get('suspected_cause') or ''}")
    evidence = report.get("evidence") or []
    if evidence:
        st.markdown("**证据**")
        for line in evidence:
            st.write(f"- {line}")
    recommendations = report.get("recommendations") or []
    if recommendations:
        st.markdown("**建议**")
        for line in recommendations:
            st.write(f"- {line}")
    st.caption(f"置信度 {report.get('confidence') or 'low'}，日志 {report.get('queried_line_count') or 0} 条")


def _nav_label(name: str) -> str:
    """项目名刚好是导航固定项时加前缀，避免和总览、配置撞车。"""
    if name in ("总览", "配置"):
        return f"项目:{name}"
    return name


def _project_names(client: AgentClient) -> tuple[list[str], str | None]:
    overview, error = _load_overview(client)
    if error or not overview:
        return [], error
    return [item.get("project") for item in overview.get("items") or [] if item.get("project")], None


def _load_overview(client: AgentClient) -> tuple[dict | None, str | None]:
    """同一时间窗的总览在这次会话里复用。失败不写入缓存。"""
    window = st.session_state.window
    cached = st.session_state.get("overview")
    if cached and cached.get("window") == window:
        return cached, None
    try:
        cached = client.overview(window)
    except AgentError as exc:
        return None, str(exc)
    st.session_state.overview = cached
    return cached, None


def _load_labels(client: AgentClient, project: str, start: str, end: str) -> dict | None:
    """标签失败时返回 None，调用方不要画出空的环境下拉。"""
    cache = st.session_state.setdefault("labels_cache", {})
    key = f"{project}|{start}|{end}"
    if key not in cache:
        try:
            cache[key] = client.labels(project, start=start, end=end)
        except AgentError as exc:
            st.error(str(exc))
            return None
    return cache[key]


def _query_time_controls() -> tuple[str, str]:
    """快捷时段或自己选开始和结束。返回值直接交给查询接口。"""
    span = st.radio("时间", QUERY_SPANS, horizontal=True, key="query_span")
    if span != "自定义":
        return f"now-{span}", "now"
    now = datetime.now().astimezone()
    default_start = now - timedelta(hours=1)
    st.session_state.setdefault("query_start_date", default_start.date())
    st.session_state.setdefault("query_start_clock", default_start.time().replace(microsecond=0))
    st.session_state.setdefault("query_end_date", now.date())
    st.session_state.setdefault("query_end_clock", now.time().replace(microsecond=0))
    c1, c2 = st.columns(2)
    start_day = c1.date_input("开始日期", key="query_start_date")
    start_clock = c1.time_input("开始时间", key="query_start_clock")
    end_day = c2.date_input("结束日期", key="query_end_date")
    end_clock = c2.time_input("结束时间", key="query_end_clock")
    return _local_rfc3339(start_day, start_clock), _local_rfc3339(end_day, end_clock)


def _limit_control() -> int:
    choice = st.selectbox("条数", LIMIT_CHOICES, index=2, key="filter_limit_choice")
    if choice == "自定义":
        return int(st.number_input("自定义条数", min_value=1, max_value=500, value=100, key="filter_limit_custom"))
    return int(choice)


def _local_rfc3339(day, clock: time) -> str:
    """日期和时间按本机时区拼成 RFC3339，避免被当成 UTC。"""
    local = datetime.now().astimezone()
    combined = datetime.combine(day, clock).replace(tzinfo=local.tzinfo)
    return combined.isoformat(timespec="seconds")


def _alert_filters() -> tuple[str | None, str | None, str]:
    span = st.radio("告警时间", ALERT_SPANS, horizontal=True, key="alert_span")
    keyword = st.text_input("告警关键字", key="alert_keyword")
    if span == "全部":
        return None, None, keyword
    if span == "自定义":
        now = datetime.now().astimezone()
        default_start = now - timedelta(days=7)
        st.session_state.setdefault("alert_start_date", default_start.date())
        st.session_state.setdefault("alert_start_clock", time(0, 0))
        st.session_state.setdefault("alert_end_date", now.date())
        st.session_state.setdefault("alert_end_clock", now.time().replace(microsecond=0))
        c1, c2 = st.columns(2)
        start_day = c1.date_input("告警开始日期", key="alert_start_date")
        start_clock = c1.time_input("告警开始时间", key="alert_start_clock")
        end_day = c2.date_input("告警结束日期", key="alert_end_date")
        end_clock = c2.time_input("告警结束时间", key="alert_end_clock")
        return _local_rfc3339(start_day, start_clock), _local_rfc3339(end_day, end_clock), keyword
    return f"now-{span}", "now", keyword


def _skip_text(skipped: str | None) -> str:
    mapping = {
        None: "已分析",
        "": "已分析",
        "cooldown": "冷却中，沿用上次分析",
        "no_selector": "没有日志范围",
        "analyze_error": "分析失败",
    }
    return mapping.get(skipped, skipped or "")


def _choose(label: str, options: list, state_key: str, default):
    if state_key not in st.session_state or st.session_state[state_key] not in options:
        st.session_state[state_key] = default
    return st.selectbox(label, options, key=state_key)


def _query_body(
    project: str,
    start: str,
    end: str,
    environment: str,
    service: str,
    host: str,
    level: str,
    keyword: str,
    trace_id: str,
    limit: int,
) -> dict:
    """下拉里的「全部」不传给接口。级别交给服务端编译成日志里的 ERROR / WARN。"""
    body = {
        "project": project,
        "start": start,
        "end": end,
        "limit": int(limit),
    }
    if environment != "全部":
        body["environment"] = environment
    if service != "全部":
        body["service"] = service
    if host != "全部":
        body["host"] = host
    if keyword and keyword.strip():
        body["text_contains"] = keyword.strip()
    if trace_id and trace_id.strip():
        body["trace_id"] = trace_id.strip()
    if level == "ERROR":
        body["severity"] = "error"
    elif level == "WARN":
        body["severity"] = "warn"
    return body


def _status(errors: int, warns: int) -> str:
    if errors > 0:
        return "有 ERROR"
    if warns > WARN_BURST:
        return "WARN 偏多"
    return "正常"


# 背景用浅色、文字用深色，表格在浅色主题下仍能读清。
_STATUS_COLORS = {
    "有 ERROR": "background-color: #fee4e2; color: #b42318",
    "WARN 偏多": "background-color: #fef0c7; color: #b54708",
    "正常": "background-color: #d1fadf; color: #067647",
}


def _color_status(rows: list[dict]) -> pd.io.formats.style.Styler:
    """把状态文字映射成单元格颜色，供 Streamlit 表格渲染。"""

    def paint(column: pd.Series) -> list[str]:
        return [_STATUS_COLORS.get(str(value), "") for value in column]

    frame = pd.DataFrame(rows)
    return frame.style.apply(paint, subset=["状态"])


if __name__ == "__main__":
    main()
