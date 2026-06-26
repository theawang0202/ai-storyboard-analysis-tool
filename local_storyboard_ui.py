import cgi
import csv
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


PROJECT_DIR = Path(__file__).resolve().parent
ANALYST_SCRIPT = PROJECT_DIR / "pro_storyboard_analyst.py"
VIDEO_LIBRARY_DIR = PROJECT_DIR / "videos"
PORT = 7861
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
JOBS: dict[str, dict] = {}


def run_quiet_subprocess(cmd: list[str], **kwargs):
    if sys.platform.startswith("win"):
        kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return subprocess.run(cmd, **kwargs)


HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>分镜学习拆解工具</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f4f6f8;
      --panel: #fff;
      --text: #1f2933;
      --muted: #687282;
      --line: #d9dee7;
      --soft-line: #edf0f5;
      --accent: #2563eb;
      --accent-dark: #1d4ed8;
      --accent-soft: #eff6ff;
      --teal: #0f766e;
      --teal-soft: #ecfdf5;
      --amber: #b45309;
      --amber-soft: #fffbeb;
      --ok: #0f766e;
      --bad: #b42318;
      --shadow: 0 14px 34px rgba(31, 41, 55, .08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    header {
      padding: 18px 28px;
      border-bottom: 1px solid var(--line);
      background: var(--panel);
    }
    .topbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      max-width: 1320px;
      margin: 0 auto;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }
    .brand-mark {
      width: 42px;
      height: 42px;
      border-radius: 8px;
      display: block;
      object-fit: cover;
      background: #f8fafc;
      border: 1px solid var(--line);
      flex: 0 0 auto;
    }
    h1 { margin: 0; font-size: 22px; line-height: 1.2; }
    header p { margin: 5px 0 0; color: var(--muted); font-size: 13px; }
    .summary {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      justify-content: flex-end;
      color: #334155;
      font-size: 13px;
    }
    .summary span {
      padding: 7px 10px;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: #f8fafc;
      white-space: nowrap;
    }
    main {
      display: grid;
      grid-template-columns: minmax(340px, 390px) minmax(0, 1fr);
      gap: 18px;
      padding: 18px;
      max-width: 1360px;
      margin: 0 auto;
    }
    section {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 16px;
      box-shadow: var(--shadow);
    }
    h2 { margin: 0 0 14px; font-size: 17px; }
    h3 { margin: 16px 0 10px; font-size: 14px; color: #1f2937; }
    label { display: block; margin: 12px 0 6px; font-size: 13px; color: #334155; }
    select, input {
      width: 100%;
      padding: 9px 10px;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      background: #fff;
      color: var(--text);
      font-size: 14px;
    }
    select:focus, input:focus {
      outline: 2px solid rgba(37, 99, 235, .18);
      border-color: var(--accent);
    }
    .row {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .check {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 12px;
      color: #334155;
      font-size: 14px;
    }
    .check input { width: auto; }
    .switch {
      justify-content: space-between;
      padding: 10px 12px;
      border: 1px solid var(--soft-line);
      border-radius: 8px;
      background: #fbfcfe;
    }
    .switch span {
      font-weight: 700;
      color: #1f2937;
    }
    .switch input {
      width: 18px;
      height: 18px;
      accent-color: var(--accent);
    }
    .kimi-card {
      margin-top: 14px;
      padding: 12px;
      border: 1px solid var(--soft-line);
      border-radius: 8px;
      background: #fff;
    }
    .kimi-controls {
      margin-top: 8px;
      transition: opacity .16s ease;
    }
    .kimi-controls.disabled {
      opacity: .45;
    }
    .kimi-controls.disabled button,
    .kimi-controls.disabled input {
      cursor: not-allowed;
    }
    details {
      margin-top: 14px;
      border: 1px solid var(--soft-line);
      border-radius: 8px;
      background: #fbfcfe;
    }
    summary {
      cursor: pointer;
      padding: 11px 12px;
      color: #334155;
      font-size: 13px;
      font-weight: 700;
    }
    details .details-body {
      padding: 0 12px 12px;
      border-top: 1px solid var(--soft-line);
    }
    .segment {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(88px, 1fr));
      gap: 6px;
      margin-top: 8px;
    }
    .segment button {
      margin: 0;
      padding: 8px 6px;
      border: 1px solid var(--line);
      border-radius: 6px;
      background: #fff;
      color: #334155;
      font-size: 13px;
    }
    .segment button.active {
      background: #111827;
      color: #fff;
      border-color: #111827;
    }
    button {
      width: 100%;
      margin-top: 16px;
      padding: 11px 14px;
      border: 0;
      border-radius: 6px;
      background: var(--accent);
      color: #fff;
      font-size: 15px;
      cursor: pointer;
    }
    button:hover { background: var(--accent-dark); }
    button:disabled { opacity: .6; cursor: wait; }
    .primary-btn {
      min-height: 46px;
      font-weight: 700;
      box-shadow: 0 10px 22px rgba(37, 99, 235, .2);
    }
    video {
      width: 100%;
      max-height: 520px;
      background: #111827;
      border-radius: 8px;
      border: 1px solid var(--line);
    }
    .meta, .hint { color: var(--muted); font-size: 13px; line-height: 1.6; }
    .hint { margin: 8px 0 0; }
    .status {
      margin: 12px 0;
      padding: 10px 12px;
      border-radius: 6px;
      background: #eef2ff;
      color: #3730a3;
      font-size: 14px;
      border: 1px solid #c7d2fe;
    }
    .status.done { background: #ecfdf3; color: var(--ok); }
    .status.error { background: #fef3f2; color: var(--bad); }
    .result-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 14px;
    }
    .result-head h2 { margin: 0; }
    .pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 28px;
      padding: 5px 9px;
      border-radius: 999px;
      background: var(--teal-soft);
      color: var(--teal);
      font-size: 12px;
      font-weight: 700;
      white-space: nowrap;
    }
    pre {
      max-height: 280px;
      overflow: auto;
      padding: 12px;
      background: #111827;
      color: #dbeafe;
      border-radius: 8px;
      white-space: pre-wrap;
      font-size: 12px;
      border: 1px solid #1f2937;
    }
    .actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-top: 10px;
    }
    .actions a {
      display: inline-flex;
      align-items: center;
      padding: 9px 12px;
      border-radius: 6px;
      border: 1px solid var(--line);
      color: var(--accent-dark);
      text-decoration: none;
      background: #fff;
      font-size: 14px;
      font-weight: 700;
    }
    .actions a:hover { background: var(--accent-soft); }
    .actions button {
      width: auto;
      margin: 0;
      display: inline-flex;
      align-items: center;
      padding: 9px 12px;
      border-radius: 6px;
      border: 1px solid var(--line);
      background: #fff;
      color: var(--accent-dark);
      font-size: 14px;
      font-weight: 700;
      box-shadow: none;
    }
    .actions button:hover { background: var(--accent-soft); }
    .actions button:disabled { opacity: .6; cursor: wait; }
    .dropzone {
      margin: 0 0 14px;
      padding: 18px;
      border: 1.5px dashed #9aa7b8;
      border-radius: 8px;
      background: #f8fafc;
      text-align: center;
      color: #475569;
      transition: .16s ease;
    }
    .dropzone strong { display: block; margin-bottom: 4px; color: #1e293b; }
    .dropzone.dragover {
      border-color: var(--accent);
      background: #eff6ff;
      color: var(--accent-dark);
    }
    .dropzone input {
      display: none;
    }
    @media (max-width: 900px) {
      .topbar { align-items: flex-start; flex-direction: column; }
      .summary { justify-content: flex-start; }
      main { grid-template-columns: 1fr; padding: 12px; }
    }
  </style>
</head>
<body>
  <header>
    <div class="topbar">
      <div class="brand">
        <img class="brand-mark" src="/files/assets/storyboard_tool_icon_v2.png" alt="">
        <div>
          <h1>分镜学习拆解工具</h1>
          <p>本地视频拆解、代表帧、台词转写与模仿拍摄清单</p>
        </div>
      </div>
      <div class="summary">
        <span id="videoCount">视频：0 个</span>
        <span id="reportSummary">报告：未选择</span>
      </div>
    </div>
  </header>
  <main>
    <section>
      <h2>分析设置</h2>
      <div id="dropzone" class="dropzone">
        <strong>拖入视频导入素材库</strong>
        <span>或点击选择视频文件</span>
        <input id="fileInput" type="file" accept="video/*">
      </div>
      <label for="video">本地视频</label>
      <select id="video"></select>

      <h3>推荐设置</h3>
      <label for="shotMode">抽镜头方式</label>
      <select id="shotMode">
        <option value="hybrid">混合模式（推荐）</option>
        <option value="scene">智能镜头识别</option>
        <option value="interval">固定间隔抽帧</option>
      </select>

      <label class="check"><input id="skipTranscript" type="checkbox"> 跳过台词转写</label>

      <div class="row">
        <div>
          <label for="whisperModel">语音识别强度</label>
          <select id="whisperModel">
            <option value="tiny">轻量</option>
            <option value="base">标准</option>
            <option value="small" selected>精细</option>
            <option value="medium">高精度</option>
          </select>
        </div>
        <div>
          <label for="language">台词语言</label>
          <select id="language">
            <option value="zh" selected>中文</option>
            <option value="">自动</option>
            <option value="en">英文</option>
            <option value="ja">日文</option>
            <option value="ko">韩文</option>
          </select>
        </div>
      </div>

      <div class="kimi-card">
        <label class="check switch">
          <span>启用 Kimi 视觉分析</span>
          <input id="enableKimi" type="checkbox">
        </label>
        <p class="hint">关闭时只拆镜头和生成表格，不消耗 Kimi token。打开后会预填景别、构图、情绪、标签和分析内容。</p>
        <div id="kimiControls" class="kimi-controls disabled">
          <label for="kimiMaxShots">Kimi 分析张数</label>
          <input id="kimiMaxShots" type="number" min="1" max="200" step="1" value="3" disabled>
          <div class="segment" id="kimiPresets">
            <button type="button" data-value="3" class="active" disabled>试读 3 张</button>
            <button type="button" data-value="10" disabled>深读 10 张</button>
            <button type="button" data-value="30" disabled>批量 30 张</button>
          </div>
        </div>
      </div>

      <details>
        <summary>进阶参数</summary>
        <div class="details-body">
          <div class="row">
            <div>
              <label for="interval">固定间隔（秒）</label>
              <input id="interval" type="number" min="0.5" max="20" step="0.5" value="2">
            </div>
            <div>
              <label for="minShotLen">最短镜头（秒）</label>
              <input id="minShotLen" type="number" min="0.3" max="10" step="0.1" value="1">
            </div>
          </div>

          <div class="row">
            <div>
              <label for="sceneThreshold">片段精细度</label>
              <input id="sceneThreshold" type="number" min="0.05" max="0.9" step="0.05" value="0.35">
            </div>
            <div>
              <label for="pysceneThreshold">镜头识别精细度</label>
              <input id="pysceneThreshold" type="number" min="10" max="60" step="1" value="27">
            </div>
          </div>
        </div>
      </details>

      <button id="startBtn" class="primary-btn">开始分析</button>
    </section>

    <section>
      <div class="result-head">
        <h2>预览与结果</h2>
        <span class="pill" id="runMode">待开始</span>
      </div>
      <video id="preview" controls></video>
      <p class="meta" id="videoMeta"></p>
      <div id="status" class="status">等待开始</div>
      <div class="actions" id="actions"></div>
      <pre id="log"></pre>
    </section>
  </main>
  <script>
    const $ = (id) => document.getElementById(id);
    let videos = [];
    let currentJob = null;

    function setPhase(phase) {
      const labels = {
        import: "报告：等待导入",
        setup: "报告：未生成",
        analyze: "报告：分析中",
        report: "报告：已有"
      };
      $("reportSummary").textContent = labels[phase] || "报告：未选择";
    }

    function setRunMode(text) {
      $("runMode").textContent = text;
    }

    function updateKimiControls() {
      const enabled = $("enableKimi").checked;
      $("kimiControls").classList.toggle("disabled", !enabled);
      $("kimiMaxShots").disabled = !enabled;
      document.querySelectorAll("#kimiPresets button").forEach(button => {
        button.disabled = !enabled;
      });
      if (enabled && Number($("kimiMaxShots").value) <= 0) {
        $("kimiMaxShots").value = 3;
      }
    }

    async function api(path, options) {
      const res = await fetch(path, options);
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    }

    function selectedVideo() {
      return videos.find(v => v.path === $("video").value);
    }

    function renderResultActions(v) {
      const actions = [];
      if (v.report_html) actions.push(`<a href="${v.report_html}" target="_blank">打开已有 HTML 报告</a>`);
      if (v.report_md) actions.push(`<a href="${v.report_md}" target="_blank">打开已有 Markdown 报告</a>`);
      if (v.report_xlsx) actions.push(`<a href="${v.report_xlsx}" target="_blank">打开已有 Excel 表格</a>`);
      if (v.report_xlsx) actions.push(`<button type="button" id="exportShotsBtn">导出镜头图片包</button>`);
      if (v.shots_zip) actions.push(`<a href="${v.shots_zip}" target="_blank">下载镜头图片包</a>`);
      $("actions").innerHTML = actions.join("");
      const exportBtn = $("exportShotsBtn");
      if (exportBtn) exportBtn.addEventListener("click", exportShots);
      return actions.length;
    }

    function updatePreview() {
      const v = selectedVideo();
      if (!v) return;
      $("preview").src = `/files/${encodeURIComponent(v.path)}`;
      $("videoMeta").textContent = `${v.name} · ${v.size_mb.toFixed(1)} MB · ${v.location}`;
      const actionCount = renderResultActions(v);
      setPhase(actionCount ? "report" : "setup");
      setRunMode(actionCount ? "已有报告" : "可分析");
      if (actionCount) {
        $("status").className = "status done";
        $("status").textContent = "已有报告可打开，也可以重新分析生成新版本。";
      } else {
        $("status").className = "status";
        $("status").textContent = "视频已就绪，可以开始分析。";
      }
    }

    async function importVideo(file) {
      if (!file) return;
      const form = new FormData();
      form.append("video", file);
      $("status").className = "status";
      $("status").textContent = `正在导入：${file.name}`;
      setPhase("import");
      setRunMode("导入中");
      $("startBtn").disabled = true;
      try {
        const result = await api("/api/import", { method: "POST", body: form });
        await loadVideos();
        $("video").value = result.video_path;
        updatePreview();
        $("status").className = "status done";
        $("status").textContent = "导入完成，可以开始分析。";
        setPhase("setup");
        setRunMode("可分析");
      } catch (err) {
        $("status").className = "status error";
        $("status").textContent = err.message;
        setRunMode("导入失败");
      } finally {
        $("startBtn").disabled = false;
        $("fileInput").value = "";
      }
    }

    async function exportShots() {
      const v = selectedVideo();
      if (!v) return;
      const btn = $("exportShotsBtn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "正在导出...";
      }
      $("status").className = "status";
      $("status").textContent = "正在按 Excel 的图片名导出镜头图片包...";
      try {
        const result = await api("/api/export-shots", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({ video: v.path })
        });
        await loadVideos(v.path);
        $("status").className = "status done";
        $("status").textContent = `已导出 ${result.count} 张镜头图片，可以下载镜头图片包。`;
      } catch (err) {
        $("status").className = "status error";
        $("status").textContent = err.message;
        if (btn) {
          btn.disabled = false;
          btn.textContent = "导出镜头图片包";
        }
      }
    }

    async function loadVideos(preferredPath = "") {
      const data = await api("/api/videos");
      videos = data.videos;
      $("video").innerHTML = videos.map(v => `<option value="${v.path}">${v.name}</option>`).join("");
      $("videoCount").textContent = `视频：${videos.length} 个`;
      if (!videos.length) {
        $("status").textContent = "项目目录里没有找到视频文件。";
        setPhase("import");
        setRunMode("待导入");
        $("startBtn").disabled = true;
        return;
      }
      if (preferredPath && videos.some(v => v.path === preferredPath)) {
        $("video").value = preferredPath;
      }
      $("startBtn").disabled = false;
      updatePreview();
    }

    function collectPayload() {
      return {
        video: $("video").value,
        shot_mode: $("shotMode").value,
        interval: Number($("interval").value),
        min_shot_len: Number($("minShotLen").value),
        scene_threshold: Number($("sceneThreshold").value),
        pyscene_threshold: Number($("pysceneThreshold").value),
        skip_transcript: $("skipTranscript").checked,
        whisper_model: $("whisperModel").value,
        language: $("language").value,
        kimi_max_shots: $("enableKimi").checked ? Number($("kimiMaxShots").value) : 0
      };
    }

    async function startAnalysis() {
      $("startBtn").disabled = true;
      $("status").className = "status";
      $("status").textContent = "正在启动分析任务...";
      setPhase("analyze");
      setRunMode("分析中");
      $("log").textContent = "";
      $("actions").innerHTML = "";
      try {
        const job = await api("/api/analyze", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(collectPayload())
        });
        currentJob = job.id;
        pollJob();
      } catch (err) {
        $("startBtn").disabled = false;
        $("status").className = "status error";
        $("status").textContent = err.message;
        setPhase("setup");
        setRunMode("启动失败");
      }
    }

    async function pollJob() {
      if (!currentJob) return;
      const job = await api(`/api/jobs/${currentJob}`);
      $("status").textContent = job.status === "running" ? "分析中..." : (job.status === "done" ? "分析完成" : "分析失败");
      $("status").className = `status ${job.status === "done" ? "done" : job.status === "error" ? "error" : ""}`;
      setRunMode(job.status === "running" ? "分析中" : (job.status === "done" ? "已完成" : "分析失败"));
      $("log").textContent = [job.command, job.stdout, job.stderr].filter(Boolean).join("\n\n");
      if (job.status === "running") {
        setTimeout(pollJob, 1200);
      } else {
        $("startBtn").disabled = false;
        const links = [];
        if (job.report_html) links.push(`<a href="${job.report_html}" target="_blank">打开 HTML 报告</a>`);
        if (job.report_md) links.push(`<a href="${job.report_md}" target="_blank">打开 Markdown 报告</a>`);
        if (job.report_xlsx) links.push(`<a href="${job.report_xlsx}" target="_blank">打开 Excel 表格</a>`);
        $("actions").innerHTML = links.join("");
        setPhase(job.status === "done" ? "report" : "setup");
        loadVideos();
      }
    }

    $("video").addEventListener("change", updatePreview);
    $("startBtn").addEventListener("click", startAnalysis);
    $("enableKimi").addEventListener("change", updateKimiControls);
    $("kimiMaxShots").addEventListener("input", () => {
      document.querySelectorAll("#kimiPresets button").forEach(button => {
        button.classList.toggle("active", Number(button.dataset.value) === Number($("kimiMaxShots").value));
      });
    });
    document.querySelectorAll("#kimiPresets button").forEach(button => {
      button.addEventListener("click", () => {
        $("kimiMaxShots").value = button.dataset.value;
        document.querySelectorAll("#kimiPresets button").forEach(item => item.classList.remove("active"));
        button.classList.add("active");
      });
    });
    updateKimiControls();
    $("dropzone").addEventListener("click", () => $("fileInput").click());
    $("fileInput").addEventListener("change", (event) => importVideo(event.target.files[0]));
    $("dropzone").addEventListener("dragover", (event) => {
      event.preventDefault();
      $("dropzone").classList.add("dragover");
    });
    $("dropzone").addEventListener("dragleave", () => $("dropzone").classList.remove("dragover"));
    $("dropzone").addEventListener("drop", (event) => {
      event.preventDefault();
      $("dropzone").classList.remove("dragover");
      importVideo(event.dataTransfer.files[0]);
    });
    loadVideos().catch(err => {
      $("status").className = "status error";
      $("status").textContent = err.message;
    });
  </script>
</body>
</html>
"""


def json_response(handler: BaseHTTPRequestHandler, payload: dict, status: int = 200) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def text_response(handler: BaseHTTPRequestHandler, text: str, status: int = 200) -> None:
    raw = text.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)


def safe_project_path(raw_path: str) -> Path:
    rel = unquote(raw_path).lstrip("/\\")
    path = (PROJECT_DIR / rel).resolve()
    if PROJECT_DIR not in path.parents and path != PROJECT_DIR:
        raise ValueError("Path is outside project directory.")
    return path


def sanitize_filename(name: str) -> str:
    path = Path(name)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", path.stem).strip(" .")
    suffix = path.suffix.lower()
    if not stem:
        stem = "video"
    return f"{stem}{suffix}"


def sanitize_export_filename(name: str, fallback: str) -> str:
    candidate = (name or "").strip() or fallback
    suffix = Path(candidate).suffix.lower()
    stem = Path(candidate).stem if suffix else candidate
    stem = re.sub(r"\s+", "_", stem.strip())
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem).strip(" ._")
    if not stem:
        stem = fallback
    if not suffix:
        suffix = ".jpg"
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        suffix = ".jpg"
    if len(stem) > 110:
        stem = stem[:110].rstrip(" ._")
    return f"{stem}{suffix}"


def unique_export_path(directory: Path, filename: str, used: set[str]) -> Path:
    candidate = directory / filename
    stem = candidate.stem
    suffix = candidate.suffix
    index = 2
    while candidate.name.lower() in used:
        candidate = directory / f"{stem}_{index}{suffix}"
        index += 1
    used.add(candidate.name.lower())
    return candidate


def unique_library_path(filename: str) -> Path:
    VIDEO_LIBRARY_DIR.mkdir(exist_ok=True)
    safe_name = sanitize_filename(filename)
    candidate = VIDEO_LIBRARY_DIR / safe_name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    index = 2
    while True:
        next_candidate = VIDEO_LIBRARY_DIR / f"{stem}_{index}{suffix}"
        if not next_candidate.exists():
            return next_candidate
        index += 1


def iter_video_files() -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for base, location in ((PROJECT_DIR, "项目根目录"), (VIDEO_LIBRARY_DIR, "素材库")):
        if not base.exists():
            continue
        for path in sorted(base.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and path.suffix.lower() in VIDEO_EXTS:
                out.append((path, location))
    return out


def list_videos() -> list[dict]:
    out = []
    for path, location in iter_video_files():
        report_dir = PROJECT_DIR / f"analysis_{path.stem}"
        report_html = report_dir / f"{path.stem}_storyboard.html"
        report_md = report_dir / f"{path.stem}_storyboard.md"
        report_xlsx = report_dir / f"{path.stem}_storyboard.xlsx"
        shots_zip = report_dir / f"{path.stem}_shots.zip"
        rel_path = path.relative_to(PROJECT_DIR).as_posix()
        out.append(
            {
                "name": f"{path.name}（{location}）" if location != "项目根目录" else path.name,
                "path": rel_path,
                "location": location,
                "size_mb": path.stat().st_size / 1024 / 1024,
                "report_html": f"/files/{report_html.relative_to(PROJECT_DIR).as_posix()}" if report_html.exists() else "",
                "report_md": f"/files/{report_md.relative_to(PROJECT_DIR).as_posix()}" if report_md.exists() else "",
                "report_xlsx": f"/files/{report_xlsx.relative_to(PROJECT_DIR).as_posix()}" if report_xlsx.exists() else "",
                "shots_zip": f"/files/{shots_zip.relative_to(PROJECT_DIR).as_posix()}" if shots_zip.exists() else "",
            }
        )
    return out


def resolve_export_source(analysis_dir: Path, raw_path: str) -> Path:
    raw_path = (raw_path or "").strip()
    if not raw_path:
        raise ValueError("Excel 缺少原始图片路径。")
    raw = Path(raw_path)
    candidates = []
    if raw.is_absolute():
        candidates.append(raw.resolve())
    else:
        candidates.append((analysis_dir / raw).resolve())
        candidates.append((PROJECT_DIR / raw).resolve())
    for candidate in candidates:
        if candidate.is_file() and (candidate == PROJECT_DIR or PROJECT_DIR in candidate.parents):
            return candidate
    raise ValueError(f"找不到原始图片：{raw_path}")


def export_shots_from_excel(video_name: str) -> dict:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("未安装 openpyxl，请先执行 pip install -r requirements.txt。") from exc

    video = safe_project_path(video_name)
    if not video.is_file() or video.suffix.lower() not in VIDEO_EXTS:
        raise ValueError("Video file not found.")

    analysis_dir = PROJECT_DIR / f"analysis_{video.stem}"
    xlsx_path = analysis_dir / f"{video.stem}_storyboard.xlsx"
    if not xlsx_path.is_file():
        raise ValueError("还没有找到 Excel 表格，请先完成一次分析。")

    wb = load_workbook(xlsx_path, data_only=True)
    if "分镜拆解" not in wb.sheetnames:
        raise ValueError("Excel 中缺少“分镜拆解”工作表。")
    ws = wb["分镜拆解"]
    headers = {str(cell.value).strip(): idx for idx, cell in enumerate(ws[1], start=1) if cell.value}
    required = ["序号", "时间段", "图片名", "原始图片路径"]
    missing = [name for name in required if name not in headers]
    if missing:
        raise ValueError(f"Excel 缺少必要列：{', '.join(missing)}")

    export_dir = analysis_dir / "exported_shots"
    export_dir.mkdir(parents=True, exist_ok=True)
    zip_path = analysis_dir / f"{video.stem}_shots.zip"
    index_path = export_dir / "index.csv"
    used: set[str] = set()
    exported: list[dict] = []

    for row in range(2, ws.max_row + 1):
        seq = ws.cell(row=row, column=headers["序号"]).value
        raw_image = ws.cell(row=row, column=headers["原始图片路径"]).value
        if not seq and not raw_image:
            continue
        try:
            seq_int = int(seq)
        except Exception:
            seq_int = row - 1
        time_range = str(ws.cell(row=row, column=headers["时间段"]).value or "").strip()
        image_name = str(ws.cell(row=row, column=headers["图片名"]).value or "").strip()
        fallback_name = f"{video.stem}_{seq_int:03d}.jpg"
        target_name = sanitize_export_filename(image_name, fallback=fallback_name)
        source = resolve_export_source(analysis_dir, str(raw_image or ""))
        target = unique_export_path(export_dir, target_name, used)
        shutil.copy2(source, target)
        exported.append(
            {
                "序号": seq_int,
                "时间段": time_range,
                "导出图片名": target.name,
                "原始图片路径": str(raw_image or ""),
            }
        )

    if not exported:
        raise ValueError("Excel 里没有可导出的镜头图片。")

    with index_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["序号", "时间段", "导出图片名", "原始图片路径"])
        writer.writeheader()
        writer.writerows(exported)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in exported:
            file_path = export_dir / item["导出图片名"]
            zf.write(file_path, arcname=f"shots/{file_path.name}")
        zf.write(index_path, arcname="index.csv")

    return {
        "count": len(exported),
        "zip_url": f"/files/{zip_path.relative_to(PROJECT_DIR).as_posix()}",
        "zip_path": str(zip_path),
        "export_dir": str(export_dir),
    }


def build_command(payload: dict) -> list[str]:
    video = safe_project_path(payload["video"])
    if not video.is_file() or video.suffix.lower() not in VIDEO_EXTS:
        raise ValueError("Video file not found.")

    cmd = [
        sys.executable,
        str(ANALYST_SCRIPT),
        str(video),
        "--shot-mode",
        str(payload.get("shot_mode", "hybrid")),
        "--interval",
        str(payload.get("interval", 2.0)),
        "--min-shot-len",
        str(payload.get("min_shot_len", 1.0)),
        "--scene-threshold",
        str(payload.get("scene_threshold", 0.35)),
        "--pyscene-threshold",
        str(payload.get("pyscene_threshold", 27.0)),
        "--kimi-max-shots",
        str(int(payload.get("kimi_max_shots", 0))),
    ]
    if payload.get("skip_transcript"):
        cmd.append("--skip-transcript")
    else:
        cmd.extend(["--whisper-model", str(payload.get("whisper_model", "small"))])
        language = str(payload.get("language", "zh"))
        if language:
            cmd.extend(["--language", language])
    return cmd


def report_paths_for(video_name: str) -> tuple[str, str, str]:
    video = safe_project_path(video_name)
    report_dir = PROJECT_DIR / f"analysis_{video.stem}"
    html_path = report_dir / f"{video.stem}_storyboard.html"
    md_path = report_dir / f"{video.stem}_storyboard.md"
    xlsx_path = report_dir / f"{video.stem}_storyboard.xlsx"
    html_url = f"/files/{html_path.relative_to(PROJECT_DIR).as_posix()}" if html_path.exists() else ""
    md_url = f"/files/{md_path.relative_to(PROJECT_DIR).as_posix()}" if md_path.exists() else ""
    xlsx_url = f"/files/{xlsx_path.relative_to(PROJECT_DIR).as_posix()}" if xlsx_path.exists() else ""
    return html_url, md_url, xlsx_url


def run_job(job_id: str, payload: dict) -> None:
    job = JOBS[job_id]
    try:
        cmd = build_command(payload)
        job["command"] = " ".join(f'"{part}"' if " " in part else part for part in cmd)
        result = run_quiet_subprocess(
            cmd,
            cwd=str(PROJECT_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        job["stdout"] = result.stdout
        job["stderr"] = result.stderr
        job["returncode"] = result.returncode
        html_url, md_url, xlsx_url = report_paths_for(payload["video"])
        job["report_html"] = html_url
        job["report_md"] = md_url
        job["report_xlsx"] = xlsx_url
        job["status"] = "done" if result.returncode == 0 else "error"
    except Exception as exc:
        job["stderr"] = str(exc)
        job["status"] = "error"
    finally:
        job["finished_at"] = time.time()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if parsed.path == "/api/videos":
            json_response(self, {"videos": list_videos()})
            return
        if parsed.path.startswith("/api/jobs/"):
            job_id = parsed.path.rsplit("/", 1)[-1]
            job = JOBS.get(job_id)
            if not job:
                json_response(self, {"error": "Job not found."}, status=404)
                return
            json_response(self, job)
            return
        if parsed.path.startswith("/files/"):
            try:
                path = safe_project_path(parsed.path.removeprefix("/files/"))
            except ValueError as exc:
                text_response(self, str(exc), status=403)
                return
            if not path.is_file():
                text_response(self, "File not found.", status=404)
                return
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        text_response(self, "Not found.", status=404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/import":
            try:
                form = cgi.FieldStorage(
                    fp=self.rfile,
                    headers=self.headers,
                    environ={
                        "REQUEST_METHOD": "POST",
                        "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                    },
                )
                field = form["video"] if "video" in form else None
                if field is None or not getattr(field, "filename", ""):
                    raise ValueError("No video file received.")
                filename = sanitize_filename(field.filename)
                if Path(filename).suffix.lower() not in VIDEO_EXTS:
                    raise ValueError("Unsupported video format.")
                target = unique_library_path(filename)
                with target.open("wb") as f:
                    shutil.copyfileobj(field.file, f)
                json_response(
                    self,
                    {
                        "video_path": target.relative_to(PROJECT_DIR).as_posix(),
                        "video_name": target.name,
                    },
                )
            except Exception as exc:
                json_response(self, {"error": str(exc)}, status=400)
            return

        if parsed.path == "/api/export-shots":
            length = int(self.headers.get("Content-Length", "0"))
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                result = export_shots_from_excel(str(payload.get("video", "")))
                json_response(self, result)
            except Exception as exc:
                json_response(self, {"error": str(exc)}, status=400)
            return

        if parsed.path != "/api/analyze":
            text_response(self, "Not found.", status=404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            job_id = uuid.uuid4().hex
            JOBS[job_id] = {
                "id": job_id,
                "status": "running",
                "stdout": "",
                "stderr": "",
                "command": "",
                "report_html": "",
                "report_md": "",
                "report_xlsx": "",
                "created_at": time.time(),
            }
            thread = threading.Thread(target=run_job, args=(job_id, payload), daemon=True)
            thread.start()
            json_response(self, {"id": job_id})
        except Exception as exc:
            json_response(self, {"error": str(exc)}, status=400)


def main() -> None:
    port = PORT
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}"
    print(f"Storyboard UI running at {url}")
    server.serve_forever()


if __name__ == "__main__":
    main()
