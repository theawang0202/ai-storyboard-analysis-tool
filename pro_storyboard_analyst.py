from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import List, Optional, Tuple

# --- AI / Kimi：在代码中修改开关；首次测试仅分析前 KIMI_ANALYSIS_MAX_SHOTS 张，节省 Token 与避免限流 ---
ENABLE_AI_ANALYSIS = True
KIMI_ANALYSIS_MAX_SHOTS = 3


def _format_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    td = timedelta(seconds=float(seconds))
    total_seconds = int(td.total_seconds())
    ms = int(round((float(seconds) - total_seconds) * 1000))
    h = total_seconds // 3600
    m = (total_seconds % 3600) // 60
    s = total_seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def _load_env_from_dotfiles() -> None:
    """
    读取当前工作目录下的 .env / .env.txt，把 MOONSHOT_API_KEY 等变量载入 os.environ。
    优先使用 python-dotenv；未安装时对简单 KEY=value 行做解析。
    """
    cwd = Path.cwd()
    for fname in (".env", ".env.txt"):
        path = cwd / fname
        if not path.is_file():
            continue
        try:
            from dotenv import load_dotenv

            load_dotenv(path, override=False)
        except ImportError:
            try:
                raw = path.read_text(encoding="utf-8")
            except OSError:
                continue
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val


def _ensure_ffmpeg_in_path(workdir: Path) -> Optional[Path]:
    """
    Auto-detect ffmpeg.exe in current directory and prepend to PATH.
    Returns detected path if found.
    """
    cand = workdir / "ffmpeg.exe"
    if cand.is_file():
        os.environ["PATH"] = str(workdir) + os.pathsep + os.environ.get("PATH", "")
        return cand
    return None


def _find_tool_cmd(tool_name: str) -> str:
    local_tool = Path.cwd() / f"{tool_name}.exe"
    if local_tool.is_file():
        return str(local_tool)
    found = shutil.which(tool_name)
    if found:
        return found
    raise RuntimeError(f"{tool_name} not found. Please install {tool_name} or place {tool_name}.exe in the current directory.")


def _run_quiet_subprocess(cmd: List[str], **kwargs):
    if sys.platform.startswith("win"):
        kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return subprocess.run(cmd, **kwargs)


def get_video_duration(video_path: Path) -> float:
    ffprobe_cmd = _find_tool_cmd("ffprobe")
    probe_cmd = [
        ffprobe_cmd,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    result = _run_quiet_subprocess(probe_cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def _extract_frame_at(video_path: Path, out_path: Path, timestamp_sec: float, jpg_quality: int = 95) -> bool:
    ffmpeg_cmd = _find_tool_cmd("ffmpeg")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_cmd,
        "-ss",
        f"{max(0.0, timestamp_sec):.3f}",
        "-i",
        str(video_path),
        "-vframes",
        "1",
        "-q:v",
        str(jpg_quality),
        str(out_path),
        "-y",
    ]
    try:
        _run_quiet_subprocess(cmd, capture_output=True, check=True)
    except subprocess.CalledProcessError:
        return False
    return out_path.exists() and out_path.stat().st_size > 0


def _frame_filename(prefix: str, start_t: float, end_t: Optional[float] = None) -> str:
    start = _format_ts(start_t).replace(":", "-")
    if end_t is None:
        return f"{prefix}_{start}.jpg"
    end = _format_ts(end_t).replace(":", "-")
    return f"{prefix}_{start}__{end}.jpg"


def _escape_md(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", "<br>")


def _single_line(text: str, max_chars: int = 220) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _safe_filename_part(text: str, fallback: str = "shot", max_chars: int = 80) -> str:
    text = re.sub(r"\s+", "_", (text or "").strip())
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text)
    text = text.strip(" ._")
    if not text:
        text = fallback
    if len(text) > max_chars:
        text = text[:max_chars].rstrip(" ._")
    return text or fallback


def _excel_image_name(source_video: str, shot: Shot) -> str:
    video_stem = _safe_filename_part(Path(source_video).stem or "video", fallback="video", max_chars=50)
    title = _safe_filename_part(shot.analysis.title or "镜头", fallback="镜头", max_chars=34)
    shot_size = _safe_filename_part(shot.analysis.shot_size or "待填景别", fallback="待填景别", max_chars=12)
    return f"{video_stem}_{shot.idx:03d}_{shot_size}_{title}.jpg"


def _clean_analysis_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return text
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = text.replace("**", "")
    text = re.sub(r"(?m)^\s*---+\s*$", "", text)
    text = re.sub(r"(?m)^\s*[-*]\s+", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _analysis_placeholder(prompt: str) -> ShotAnalysis:
    return ShotAnalysis(
        title="待分析镜头",
        visual="本行尚未调用视觉 AI。可以把 Kimi 分析张数调大后重新生成。",
        camera="已生成代表画面和时间段，适合先快速检查镜头结构。",
        story="待结合上下文判断该镜头在视频中的叙事功能。",
        imitate="可先观察画面里的主体、景别、机位和运动方向，手动记录可模仿点。",
        transition="待结合前后镜头补充衔接建议。",
        shot_size="",
        composition="",
        emotion="",
        tags="",
        raw=_clean_analysis_text(prompt),
    )


def _coerce_analysis(data: dict, raw: str) -> ShotAnalysis:
    def get(*names: str) -> str:
        for name in names:
            value = data.get(name)
            if value is not None and str(value).strip():
                return _clean_analysis_text(str(value))
        return ""

    return ShotAnalysis(
        title=get("title", "分镜拆解") or "未命名镜头",
        visual=get("visual", "画面", "画面内容"),
        camera=get("camera", "镜头语言"),
        story=get("story", "叙事作用"),
        imitate=get("imitate", "怎么模仿", "可模仿技巧"),
        transition=get("transition", "衔接建议"),
        shot_size=get("shot_size", "景别"),
        composition=get("composition", "构图"),
        emotion=get("emotion", "情绪"),
        tags=get("tags", "标签"),
        raw=_clean_analysis_text(raw),
    )


def parse_analysis_text(text: str, prompt: str) -> ShotAnalysis:
    raw = _clean_analysis_text(text)
    if not raw:
        return _analysis_placeholder(prompt)

    json_text = raw
    match = re.search(r"\{.*\}", raw, flags=re.S)
    if match:
        json_text = match.group(0)
    try:
        data = json.loads(json_text)
        if isinstance(data, dict):
            return _coerce_analysis(data, raw)
    except Exception:
        pass

    labels = [
        ("title", r"(?:分镜拆解|标题)"),
        ("visual", r"(?:画面|画面内容)"),
        ("camera", r"(?:镜头语言)"),
        ("story", r"(?:叙事作用)"),
        ("imitate", r"(?:怎么模仿|可模仿技巧)"),
        ("transition", r"(?:衔接建议)"),
        ("shot_size", r"(?:景别)"),
        ("composition", r"(?:构图)"),
        ("emotion", r"(?:情绪)"),
        ("tags", r"(?:标签)"),
    ]
    data: dict[str, str] = {}
    pattern = "|".join(f"(?P<{key}>{label})：" for key, label in labels)
    hits = list(re.finditer(pattern, raw))
    if hits:
        for idx, hit in enumerate(hits):
            key = hit.lastgroup or ""
            start = hit.end()
            end = hits[idx + 1].start() if idx + 1 < len(hits) else len(raw)
            data[key] = raw[start:end].strip()
        return _coerce_analysis(data, raw)

    return ShotAnalysis(
        title="未命名镜头",
        visual=raw,
        camera="",
        story="",
        imitate="",
        transition="",
        shot_size="",
        composition="",
        emotion="",
        tags="",
        raw=raw,
    )


def _resolve_image_path(output_md_path: Path, img_path: Path) -> Path:
    ip = img_path.expanduser()
    if not ip.is_absolute():
        ip = (Path.cwd() / ip).resolve()
    else:
        ip = ip.resolve()
    return ip


def _preview_variants(output_md_path: Path, img_path: Path) -> Tuple[str, str, str]:
    """
    Returns (absolute_posix, file_uri, relative_without_dot_slash) for Markdown previews.
    file_uri uses pathlib.Path.as_uri() (e.g. file:///D:/project/shots/x.jpg on Windows).
    """
    ip = _resolve_image_path(output_md_path, img_path)
    abs_posix = ip.as_posix()
    file_uri = ip.as_uri()
    md_parent = output_md_path.expanduser().resolve().parent
    try:
        rel = ip.relative_to(md_parent)
    except ValueError:
        rel = Path(os.path.relpath(str(ip), str(md_parent)))
    rp = rel.as_posix()
    if rp.startswith("./"):
        rel_simple = rp[2:]
    else:
        rel_simple = rp
    return abs_posix, file_uri, rel_simple


def _prompt_path_ref(
    abs_posix: str,
    rel_simple: str,
    preview_path_style: str,
) -> str:
    if preview_path_style == "absolute":
        return abs_posix
    return rel_simple


def _absolute_asset_path(path: Path) -> Path:
    p = path.expanduser()
    if not p.is_absolute():
        return (Path.cwd() / p).resolve()
    return p.resolve()


class MoonshotKimiVisionClient:
    """
    Moonshot（Kimi）视觉接口：通过 OpenAI 兼容 SDK 调用，失败时返回占位文案且不抛异常。
    """

    FAIL_PLACEHOLDER = "AI分析请求失败"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.moonshot.cn/v1",  # 使用中国区端点
        model: str = "kimi-k2.5",
        timeout: float = 120.0,
    ) -> None:
        self._api_key = api_key.strip()
        self._base_url = base_url
        self._model = model
        self._timeout = timeout
        self._client: Optional[object] = None

    def _openai_client(self):
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._client

    @staticmethod
    def _image_to_data_url(image_path: Path) -> str:
        raw = _absolute_asset_path(image_path).read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        ext = image_path.suffix.lower()
        mime = {
            ".jpg": "jpeg",
            ".jpeg": "jpeg",
            ".png": "png",
            ".webp": "webp",
            ".gif": "gif",
        }.get(ext, "jpeg")
        return f"data:image/{mime};base64,{b64}"

    def analyze_shot(self, image_path: Path, director_prompt: str) -> str:
        try:
            client = self._openai_client()
        except ImportError:
            print(
                "[warn] 未安装 openai 库，无法调用 Kimi。请执行: pip install openai",
                file=sys.stderr,
            )
            return self.FAIL_PLACEHOLDER

        try:
            data_url = self._image_to_data_url(image_path)
            completion = client.chat.completions.create(
                model=self._model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url},
                            },
                            {
                                "type": "text",
                                "text": director_prompt,
                            },
                        ],
                    },
                ],
            )
            choice = completion.choices[0].message
            content = getattr(choice, "content", None) if choice else None
            if content is None or not str(content).strip():
                return self.FAIL_PLACEHOLDER
            return str(content).strip()
        except Exception as e:
            print(f"[warn] Kimi 视觉分析失败: {e}", file=sys.stderr)
            return self.FAIL_PLACEHOLDER


@dataclass(frozen=True)
class ShotAnalysis:
    title: str
    visual: str
    camera: str
    story: str
    imitate: str
    transition: str
    shot_size: str
    composition: str
    emotion: str
    tags: str
    raw: str


@dataclass(frozen=True)
class Shot:
    idx: int
    start: float
    end: float
    keyframe_t: float
    abs_posix: str
    file_uri: str
    rel_simple: str
    line: str
    ai_prompt: str
    analysis: ShotAnalysis


def _imitation_checklist(rows: List[Shot]) -> List[dict]:
    checklist: List[dict] = []
    for r in rows:
        action = _single_line(r.analysis.imitate or r.analysis.camera or r.analysis.visual)
        if not action:
            continue
        checklist.append(
            {
                "idx": r.idx,
                "time": f"{_format_ts(r.start)} - {_format_ts(r.end)}",
                "title": _single_line(r.analysis.title or f"镜头 {r.idx}", 48),
                "action": action,
                "transition": _single_line(r.analysis.transition, 180),
            }
        )
    return checklist


def extract_frames_opencv(
    video_path: Path,
    shots_dir: Path,
    interval_sec: float = 2.0,
    jpg_quality: int = 95,
) -> List[Tuple[float, float, Path]]:
    """
    Extract representative frames at a fixed interval.
    """
    shots_dir.mkdir(parents=True, exist_ok=True)
    duration_sec = get_video_duration(video_path)

    out: List[Tuple[float, float, Path]] = []
    t = 0.0

    while t <= duration_sec + 1e-6:
        end_t = min(t + float(interval_sec), duration_sec)
        out_path = shots_dir / _frame_filename("shot", t)
        if _extract_frame_at(video_path, out_path, t, jpg_quality=jpg_quality):
            out.append((t, end_t, out_path))
        t += interval_sec

    return out


def _normalize_scene_ranges(cuts: List[float], duration_sec: float, min_scene_len: float) -> List[Tuple[float, float]]:
    cuts = sorted({round(c, 3) for c in cuts if 0.05 < c < duration_sec - 0.05})
    boundaries = [0.0]
    for cut in cuts:
        if cut - boundaries[-1] >= min_scene_len:
            boundaries.append(cut)
    boundaries.append(duration_sec)

    scenes: List[Tuple[float, float]] = []
    for start_t, end_t in zip(boundaries, boundaries[1:]):
        if end_t - start_t < 0.2:
            continue
        if scenes and end_t - start_t < min_scene_len:
            scenes[-1] = (scenes[-1][0], end_t)
        else:
            scenes.append((start_t, end_t))
    return scenes or [(0.0, duration_sec)]


def detect_scenes_pyscenedetect(
    video_path: Path,
    threshold: float = 27.0,
    min_scene_len: float = 1.0,
) -> Optional[List[Tuple[float, float]]]:
    try:
        from scenedetect import SceneManager, open_video
        from scenedetect.detectors import ContentDetector
    except Exception:
        return None

    try:
        video = open_video(str(video_path))
        fps = float(getattr(video, "frame_rate", 25.0) or 25.0)
        scene_manager = SceneManager()
        scene_manager.add_detector(ContentDetector(threshold=threshold, min_scene_len=max(1, int(min_scene_len * fps))))
        scene_manager.detect_scenes(video)
        scene_list = scene_manager.get_scene_list()
        scenes = [(start.get_seconds(), end.get_seconds()) for start, end in scene_list]
        return scenes or None
    except Exception:
        return None


def detect_scenes_ffmpeg(
    video_path: Path,
    scene_threshold: float = 0.35,
    min_scene_len: float = 1.0,
) -> List[Tuple[float, float]]:
    duration_sec = get_video_duration(video_path)
    ffmpeg_cmd = _find_tool_cmd("ffmpeg")
    cmd = [
        ffmpeg_cmd,
        "-i",
        str(video_path),
        "-vf",
        f"select=gt(scene\\,{scene_threshold}),showinfo",
        "-f",
        "null",
        "-",
    ]
    result = _run_quiet_subprocess(cmd, capture_output=True, text=True)
    cuts = [float(x) for x in re.findall(r"pts_time:([0-9]+(?:\.[0-9]+)?)", result.stderr or "")]
    return _normalize_scene_ranges(cuts, duration_sec, min_scene_len)


def extract_scene_keyframes(
    video_path: Path,
    shots_dir: Path,
    scenes: List[Tuple[float, float]],
    jpg_quality: int = 95,
) -> List[Tuple[float, float, Path]]:
    shots_dir.mkdir(parents=True, exist_ok=True)
    out: List[Tuple[float, float, Path]] = []
    for start_t, end_t in scenes:
        duration = max(0.0, end_t - start_t)
        keyframe_t = start_t + min(max(duration / 2, 0.15), 1.0)
        out_path = shots_dir / _frame_filename("scene", start_t, end_t)
        if _extract_frame_at(video_path, out_path, keyframe_t, jpg_quality=jpg_quality):
            out.append((start_t, end_t, out_path))
    return out


def transcribe_with_whisper(
    video_path: Path,
    model_name: str = "small",
    language: Optional[str] = None,
) -> List[dict]:
    try:
        import whisper  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "Missing dependency: openai-whisper. Install with: pip install -U openai-whisper"
        ) from e

    model = whisper.load_model(model_name)
    result = model.transcribe(str(video_path), language=language)
    segments = result.get("segments") or []
    return list(segments)


def _collect_lines_for_window(
    segments: List[dict],
    start_t: float,
    end_t: float,
) -> str:
    lines: List[str] = []
    for s in segments:
        s0 = float(s.get("start", 0.0))
        s1 = float(s.get("end", 0.0))
        if s1 <= start_t:
            continue
        if s0 >= end_t:
            break
        text = (s.get("text") or "").strip()
        if text:
            lines.append(text)
    merged = " ".join(lines).strip()
    return merged


def build_director_prompt(start_t: float, end_t: float, dialogue: str, frame_path_str: str) -> str:
    return (
        "你是资深影视导演，也是一个擅长教创作者学习分镜的导师。"
        "请针对该镜头写一份面向学习和模仿的分镜拆解。"
        "语气要像一个懂拍摄的朋友在做复盘笔记，清楚、具体、克制，不要像论文或营销稿。\n\n"
        "输出格式要求：\n"
        "只返回一个 JSON 对象，不要写 Markdown，不要写代码块，不要写 ###、**、---。"
        "JSON 的 value 用自然中文短段落，不要堆项目符号。"
        "每个字段尽量 80-180 字，优先讲对创作者有用的判断。\n\n"
        "JSON 字段固定如下：\n"
        "{\n"
        '  "title": "给这个镜头起一个简短、准确的名字",\n'
        '  "shot_size": "只填一个景别：特写、近景、中景、全景、远景、航拍、细节；不确定就填待确认",\n'
        '  "composition": "只填一个主要构图：居中、三分法、对称、前景遮挡、框架式、留白、俯拍、仰拍；不确定就填待确认",\n'
        '  "emotion": "只填一个主要情绪：平静、紧张、温暖、孤独、轻快、压迫、治愈、悬疑；不确定就填待确认",\n'
        '  "tags": "2-4 个短标签，用中文逗号分隔，例如：人物，开场，情绪",\n'
        '  "visual": "画面在做什么，观众第一眼会接收到什么信息",\n'
        '  "camera": "构图、景别、机位、运动、光影、色彩和节奏，但不堆参数",\n'
        '  "story": "这个镜头在整支视频里承担什么叙事功能",\n'
        '  "imitate": "普通创作者可执行的低成本复刻办法",\n'
        '  "transition": "上一个或下一个镜头如何衔接，给最实用的 1-2 个方案"\n'
        "}\n\n"
        f"- 镜头时间段：{_format_ts(start_t)} - {_format_ts(end_t)}\n"
        f"- 画面预览路径：{frame_path_str}\n"
        f"- 台词/旁白：{dialogue or '（无）'}\n"
    )


def generate_storyboard_html(rows: List[Shot], output_html_path: Path, source_video: str, shot_mode: str) -> None:
    """
    Generate HTML report with styled table and images.
    """
    html_lines: List[str] = []
    html_lines.append('<!DOCTYPE html>')
    html_lines.append('<html lang="zh-CN">')
    html_lines.append('<head>')
    html_lines.append('<meta charset="UTF-8">')
    html_lines.append('<meta name="viewport" content="width=device-width, initial-scale=1.0">')
    html_lines.append('<title>分镜学习拆解报告</title>')
    html_lines.append('<style>')
    html_lines.append('''
    body {
        font-family: Arial, sans-serif;
        margin: 20px;
        background-color: #f5f5f5;
        overflow: auto;
    }
    h1 { color: #222; margin-bottom: 8px; }
    .subtle { color: #666; margin: 0 0 18px; }
    .info {
        margin: 20px 0;
        padding: 10px;
        background-color: #e8f4f8;
        border-left: 4px solid #2196F3;
    }
    table {
        min-width: 1720px;
        width: 100%;
        border-collapse: collapse;
        margin: 0;
        background-color: white;
        box-shadow: 0 2px 4px rgba(0,0,0,0.1);
    }
    th, td {
        padding: 12px;
        text-align: left;
        border-bottom: 1px solid #ddd;
    }
    th {
        background-color: #263238;
        color: white;
        font-weight: bold;
        position: sticky;
        top: 0;
        z-index: 2;
    }
    .table-wrap {
        width: 100%;
        overflow-x: auto;
        overflow-y: visible;
        border: 1px solid #ddd;
        border-radius: 8px;
        background: white;
        scrollbar-width: thin;
        scrollbar-color: #cbd5e1 transparent;
    }
    .table-wrap::-webkit-scrollbar,
    .shooting-list::-webkit-scrollbar {
        width: 8px;
        height: 8px;
    }
    .table-wrap::-webkit-scrollbar-thumb,
    .shooting-list::-webkit-scrollbar-thumb {
        background: #cbd5e1;
        border-radius: 999px;
    }
    .table-wrap::-webkit-scrollbar-track,
    .shooting-list::-webkit-scrollbar-track {
        background: transparent;
    }
    .table-hint {
        margin: 10px 0 8px;
        color: #64748b;
        font-size: 13px;
    }
    .shooting-plan {
        margin: 18px 0;
        border: 1px solid #d8dee9;
        border-radius: 8px;
        background: white;
        overflow: hidden;
    }
    .shooting-plan summary {
        cursor: pointer;
        padding: 12px 14px;
        background: #f8fafc;
        color: #1f2933;
        font-weight: 700;
    }
    .shooting-list {
        overflow: visible;
        padding: 0 14px 12px;
    }
    .plan-item {
        display: grid;
        grid-template-columns: 78px minmax(140px, 0.8fr) minmax(260px, 2fr) minmax(220px, 1.4fr);
        gap: 10px;
        padding: 10px 0;
        border-top: 1px solid #eef2f7;
        font-size: 13px;
        line-height: 1.55;
    }
    .plan-label {
        color: #64748b;
        font-weight: 700;
        white-space: nowrap;
    }
    .plan-title {
        color: #111827;
        font-weight: 700;
    }
    td {
        vertical-align: top;
        font-size: 14px;
        line-height: 1.55;
    }
    .small-cell {
        width: 72px;
        white-space: nowrap;
    }
    .time-cell {
        width: 180px;
        white-space: nowrap;
    }
    tr:hover {
        background-color: #f5f5f5;
    }
    .image-cell img {
        width: 180px;
        max-height: 120px;
        object-fit: cover;
        border: 1px solid #ddd;
        border-radius: 4px;
    }
    .text-cell {
        min-width: 180px;
        max-width: 260px;
        word-wrap: break-word;
    }
    @media (max-width: 900px) {
        body { margin: 12px; }
        .plan-item { grid-template-columns: 1fr; }
    }
    ''')
    html_lines.append('</style>')
    html_lines.append('</head>')
    html_lines.append('<body>')
    html_lines.append('<h1>分镜学习拆解报告</h1>')
    html_lines.append(f'<p class="subtle">视频：{html.escape(source_video)} ｜ 模式：{html.escape(shot_mode)} ｜ 镜头数：{len(rows)}</p>')
    html_lines.append('<div class="info">')
    html_lines.append('<p>这份报告用于学习和模仿：先看时间段与代表画面，再看台词/旁白，最后看镜头语言、叙事作用和可复刻技巧。</p>')
    html_lines.append('</div>')
    checklist = _imitation_checklist(rows)
    if checklist:
        html_lines.append('<details class="shooting-plan" open>')
        html_lines.append(f'<summary>模仿拍摄清单（{len(checklist)} 条）</summary>')
        html_lines.append('<div class="shooting-list">')
        for item in checklist:
            html_lines.append('<div class="plan-item">')
            html_lines.append(f'<div><span class="plan-label">镜头</span><br>{item["idx"]}<br>{html.escape(item["time"])}</div>')
            html_lines.append(f'<div><span class="plan-label">目标</span><br><span class="plan-title">{html.escape(item["title"])}</span></div>')
            html_lines.append(f'<div><span class="plan-label">拍摄动作</span><br>{html.escape(item["action"])}</div>')
            html_lines.append(f'<div><span class="plan-label">衔接提醒</span><br>{html.escape(item["transition"] or "按前后镜头节奏调整。")}</div>')
            html_lines.append('</div>')
        html_lines.append('</div>')
        html_lines.append('</details>')
    html_lines.append('<p class="table-hint">表格内容较宽时，可在表格区域横向滑动查看右侧字段。</p>')
    html_lines.append('<div class="table-wrap">')
    html_lines.append('<table>')
    html_lines.append('<tr>')
    html_lines.append('<th>序号</th>')
    html_lines.append('<th>时间段</th>')
    html_lines.append('<th>代表画面</th>')
    html_lines.append('<th>台词/旁白</th>')
    html_lines.append('<th>镜头标题</th>')
    html_lines.append('<th>画面内容</th>')
    html_lines.append('<th>镜头语言</th>')
    html_lines.append('<th>叙事作用</th>')
    html_lines.append('<th>怎么模仿</th>')
    html_lines.append('<th>衔接建议</th>')
    html_lines.append('</tr>')

    for r in rows:
        ts = f"{_format_ts(r.start)} - {_format_ts(r.end)}"
        html_lines.append('<tr>')
        html_lines.append(f'<td class="small-cell">{r.idx}</td>')
        html_lines.append(f'<td class="time-cell">{ts}</td>')
        html_lines.append('<td class="image-cell">')
        html_lines.append(f'<img src="{html.escape(r.rel_simple)}" alt="Frame {r.idx}">')
        html_lines.append('</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.line or "（无）")}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.title)}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.visual).replace(chr(10), "<br>")}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.camera).replace(chr(10), "<br>")}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.story).replace(chr(10), "<br>")}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.imitate).replace(chr(10), "<br>")}</td>')
        html_lines.append(f'<td class="text-cell">{html.escape(r.analysis.transition).replace(chr(10), "<br>")}</td>')
        html_lines.append('</tr>')

    html_lines.append('</table>')
    html_lines.append('</div>')
    html_lines.append('</body>')
    html_lines.append('</html>')

    html_body = '\n'.join(html_lines)
    try:
        output_html_path.write_text(html_body, encoding="utf-8")
        print(f"[info] Generated HTML report: {output_html_path}")
    except PermissionError as e:
        print(
            f"[error] 无法写入 {output_html_path}（文件可能被编辑器占用）。",
            file=sys.stderr,
        )


def generate_storyboard_excel(rows: List[Shot], output_xlsx_path: Path, source_video: str, shot_mode: str) -> None:
    """
    Generate an editable Excel workbook for shot review, tagging, notes, and later image export.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.drawing.image import Image as ExcelImage
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        print(
            "[warn] 未安装 openpyxl，已跳过 Excel 生成。请执行: pip install -r requirements.txt",
            file=sys.stderr,
        )
        return

    headers = [
        "序号",
        "时间段",
        "代表画面",
        "台词/旁白",
        "景别",
        "构图",
        "运镜",
        "情绪",
        "标签",
        "图片名",
        "我的备注",
        "镜头名称",
        "画面内容",
        "怎么模仿",
        "衔接建议",
        "起始时间",
        "结束时间",
        "原始图片路径",
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "分镜拆解"
    ws.append(headers)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:R{max(2, len(rows) + 1)}"

    header_fill = PatternFill("solid", fgColor="1F2937")
    header_font = Font(color="FFFFFF", bold=True)
    soft_fill = PatternFill("solid", fgColor="F8FAFC")
    editable_fill = PatternFill("solid", fgColor="FFF7ED")
    thin = Side(style="thin", color="E5E7EB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap_top = Alignment(vertical="top", wrap_text=True)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center
        cell.border = border

    column_widths = {
        "A": 8,
        "B": 25,
        "C": 22,
        "D": 28,
        "E": 12,
        "F": 14,
        "G": 14,
        "H": 12,
        "I": 22,
        "J": 42,
        "K": 28,
        "L": 24,
        "M": 36,
        "N": 38,
        "O": 34,
        "P": 16,
        "Q": 16,
        "R": 42,
    }
    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width

    for row_index, shot in enumerate(rows, start=2):
        ts = f"{_format_ts(shot.start)} - {_format_ts(shot.end)}"
        row_values = [
            shot.idx,
            ts,
            "见图",
            shot.line or "",
            shot.analysis.shot_size,
            shot.analysis.composition,
            "",
            shot.analysis.emotion,
            shot.analysis.tags,
            _excel_image_name(source_video, shot),
            "",
            shot.analysis.title,
            shot.analysis.visual,
            shot.analysis.imitate,
            shot.analysis.transition,
            _format_ts(shot.start),
            _format_ts(shot.end),
            shot.rel_simple,
        ]
        ws.append(row_values)
        ws.row_dimensions[row_index].height = 86
        for col_index in range(1, len(headers) + 1):
            cell = ws.cell(row=row_index, column=col_index)
            cell.alignment = center if col_index in (1, 3, 5, 6, 7, 8, 16, 17) else wrap_top
            cell.border = border
            if col_index in (5, 6, 7, 8, 9, 10, 11):
                cell.fill = editable_fill
            elif col_index in (16, 17, 18):
                cell.fill = soft_fill

        image_path = (output_xlsx_path.parent / shot.rel_simple).resolve()
        if image_path.is_file():
            try:
                img = ExcelImage(str(image_path))
                img.width = 138
                img.height = 78
                ws.add_image(img, f"C{row_index}")
            except Exception as exc:
                print(f"[warn] Excel 嵌入图片失败 {image_path}: {exc}", file=sys.stderr)

    options = wb.create_sheet("字段选项")
    option_groups = {
        "景别": ["特写", "近景", "中景", "全景", "远景", "航拍", "细节"],
        "构图": ["居中", "三分法", "对称", "前景遮挡", "框架式", "留白", "俯拍", "仰拍"],
        "运镜": ["固定", "推镜", "拉镜", "摇镜", "移镜", "跟拍", "手持", "变焦"],
        "情绪": ["平静", "紧张", "温暖", "孤独", "轻快", "压迫", "治愈", "悬疑"],
    }
    for col_index, (name, values) in enumerate(option_groups.items(), start=1):
        options.cell(row=1, column=col_index, value=name)
        options.cell(row=1, column=col_index).font = Font(bold=True)
        for row_index, value in enumerate(values, start=2):
            options.cell(row=row_index, column=col_index, value=value)
        options.column_dimensions[chr(64 + col_index)].width = 16

    max_row = max(200, len(rows) + 20)
    validations = {
        "E": '"特写,近景,中景,全景,远景,航拍,细节"',
        "F": '"居中,三分法,对称,前景遮挡,框架式,留白,俯拍,仰拍"',
        "G": '"固定,推镜,拉镜,摇镜,移镜,跟拍,手持,变焦"',
        "H": '"平静,紧张,温暖,孤独,轻快,压迫,治愈,悬疑"',
    }
    for col, formula in validations.items():
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{max_row}")

    guide = wb.create_sheet("使用说明")
    guide_rows = [
        ("这张表怎么用", "先检查每个镜头的代表画面和分析内容；Kimi 会尽量预填景别、构图、情绪和标签，运镜保留为空，建议人工判断后填写。"),
        ("图片名", "用于后续导出镜头图片包；如果留空，工具后续可以按默认规则生成。"),
        ("原始图片路径", "程序用来找到原图，后续按 Excel 导出图片包时会读取这一列。一般不要手动修改。"),
        ("标签", "可以填多个，用逗号分隔，例如：人物, 情绪, 开场。"),
        ("镜头名称", "这是镜头的短名字，便于快速扫表；可按自己的理解修改。"),
    ]
    guide.append(("项目", "说明"))
    for item in guide_rows:
        guide.append(item)
    guide.column_dimensions["A"].width = 18
    guide.column_dimensions["B"].width = 88
    for row in guide.iter_rows():
        for cell in row:
            cell.alignment = wrap_top
            cell.border = border
    for cell in guide[1]:
        cell.fill = header_fill
        cell.font = header_font

    try:
        output_xlsx_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_xlsx_path)
        print(f"[info] Generated Excel workbook: {output_xlsx_path}")
    except PermissionError as exc:
        print(f"[error] 无法写入 {output_xlsx_path}（文件可能被 Excel 占用）。", file=sys.stderr)
        raise SystemExit(1) from exc


def generate_storyboard_markdown(
    shots: List[Tuple[float, float, Path]],
    segments: List[dict],
    output_md_path: Path,
    interval_sec: float,
    preview_path_style: str = "relative",
    moonshot_api_key: Optional[str] = None,
    moonshot_base_url: str = "https://api.moonshot.ai/v1",
    moonshot_model: str = "kimi-k2.5",
    moonshot_timeout: float = 120.0,
    kimi_max_shots: int = KIMI_ANALYSIS_MAX_SHOTS,
    source_video: str = "",
    shot_mode: str = "interval",
) -> None:
    rows: List[Shot] = []
    total = len(shots)
    key = (moonshot_api_key or "").strip()
    use_kimi = bool(ENABLE_AI_ANALYSIS and key and kimi_max_shots > 0)
    kimi_client: Optional[MoonshotKimiVisionClient] = None
    if use_kimi:
        kimi_client = MoonshotKimiVisionClient(
            key,
            base_url=moonshot_base_url,
            model=moonshot_model,
            timeout=moonshot_timeout,
        )

    for i, (start_t, end_t, img_path) in enumerate(shots, start=1):
        keyframe_t = start_t + max(0.0, min((end_t - start_t) / 2, 1.0))
        dialogue = _collect_lines_for_window(segments, start_t, end_t)

        abs_posix, file_uri, rel_simple = _preview_variants(output_md_path, img_path)
        prompt_ref = _prompt_path_ref(abs_posix, rel_simple, preview_path_style)
        ai_prompt = build_director_prompt(start_t, end_t, dialogue, prompt_ref)

        if kimi_client is not None and i <= kimi_max_shots:
            print(
                f"[info] Kimi 视觉分析镜头 {i}/{min(total, kimi_max_shots)}（本批最多 {kimi_max_shots} 张）...",
                flush=True,
            )
            analysis = parse_analysis_text(kimi_client.analyze_shot(img_path, ai_prompt), ai_prompt)
        else:
            analysis = _analysis_placeholder(ai_prompt)

        rows.append(
            Shot(
                idx=i,
                start=start_t,
                end=end_t,
                keyframe_t=keyframe_t,
                abs_posix=abs_posix,
                file_uri=file_uri,
                rel_simple=rel_simple,
                line=dialogue,
                ai_prompt=ai_prompt,
                analysis=analysis,
            )
        )

    # Generate Markdown
    lines: List[str] = []
    lines.append("# 分镜学习拆解报告")
    lines.append("")
    if source_video:
        lines.append(f"- 视频：`{source_video}`")
    lines.append(f"- 分析模式：`{shot_mode}`")
    lines.append(f"- 镜头/片段数量：{len(rows)}")
    lines.append("")
    lines.append("这份报告的目标不是只描述画面，而是帮助你学习：这个镜头为什么这样拍，以及你如何在自己的视频里模仿。")
    lines.append("")
    checklist = _imitation_checklist(rows)
    if checklist:
        lines.append("## 模仿拍摄清单")
        lines.append("")
        lines.append("| 镜头 | 时间段 | 拍摄目标 | 拍摄动作 | 衔接提醒 |")
        lines.append("| ---: | :--- | :--- | :--- | :--- |")
        for item in checklist:
            lines.append(
                f"| {item['idx']} | {item['time']} | {_escape_md(item['title'])} | "
                f"{_escape_md(item['action'])} | {_escape_md(item['transition'] or '按前后镜头节奏调整。')} |"
            )
        lines.append("")
        lines.append("## 分镜明细")
        lines.append("")
    lines.append("| 序号 | 时间段 | 代表画面 | 台词/旁白 | 镜头标题 | 画面内容 | 镜头语言 | 叙事作用 | 怎么模仿 | 衔接建议 |")
    lines.append("| ---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")

    for r in rows:
        ts = f"{_format_ts(r.start)} - {_format_ts(r.end)}"
        preview_cell = f"![frame]({r.rel_simple})"
        dialogue = _escape_md(r.line)
        lines.append(
            f"| {r.idx} | {ts} | {preview_cell} | {dialogue} | "
            f"{_escape_md(r.analysis.title)} | {_escape_md(r.analysis.visual)} | {_escape_md(r.analysis.camera)} | "
            f"{_escape_md(r.analysis.story)} | {_escape_md(r.analysis.imitate)} | {_escape_md(r.analysis.transition)} |"
        )

    md_body = "\n".join(lines) + "\n"
    try:
        output_md_path.write_text(md_body, encoding="utf-8")
    except PermissionError as e:
        print(
            f"[error] 无法写入 {output_md_path}（文件可能被编辑器占用）。"
            "请关闭该文件或改用: --md-out storyboard_new.md",
            file=sys.stderr,
        )
        raise SystemExit(1) from e

    # Generate HTML report
    html_path = output_md_path.with_suffix('.html')
    generate_storyboard_html(rows, html_path, source_video=source_video, shot_mode=shot_mode)
    xlsx_path = output_md_path.with_suffix('.xlsx')
    generate_storyboard_excel(rows, xlsx_path, source_video=source_video, shot_mode=shot_mode)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Professional storyboard analyst: extract frames and generate Markdown storyboard with Whisper transcript.",
    )
    parser.add_argument("video", type=str, help="Path to input video file (e.g. .mp4)")
    parser.add_argument("--interval", type=float, default=2.0, help="Frame extraction interval seconds (default: 2)")
    parser.add_argument(
        "--shot-mode",
        type=str,
        choices=["interval", "scene", "hybrid"],
        default="hybrid",
        help="Storyboard sampling mode: interval=fixed interval, scene=shot boundary detection, hybrid=scene first then interval fallback.",
    )
    parser.add_argument(
        "--scene-threshold",
        type=float,
        default=0.35,
        help="FFmpeg scene detection threshold when PySceneDetect is unavailable (default: 0.35).",
    )
    parser.add_argument(
        "--pyscene-threshold",
        type=float,
        default=27.0,
        help="PySceneDetect content detector threshold (default: 27.0).",
    )
    parser.add_argument(
        "--min-shot-len",
        type=float,
        default=1.0,
        help="Minimum shot duration in seconds; shorter detected shots are merged (default: 1.0).",
    )
    parser.add_argument("--shots-dir", type=str, default="shots", help="Directory to save extracted frames (default: shots/)")
    parser.add_argument("--md-out", type=str, default="storyboard.md", help="Output Markdown filename (default: storyboard.md)")
    parser.add_argument("--whisper-model", type=str, default="small", help="Whisper model name (default: small)")
    parser.add_argument("--language", type=str, default=None, help="Whisper language hint (e.g. zh)")
    parser.add_argument(
        "--skip-transcript",
        action="store_true",
        help="Skip Whisper transcription and generate a visual-only storyboard report.",
    )
    parser.add_argument(
        "--kimi-max-shots",
        type=int,
        default=KIMI_ANALYSIS_MAX_SHOTS,
        help=f"Maximum frames sent to Kimi Vision in this run (default: {KIMI_ANALYSIS_MAX_SHOTS}).",
    )
    parser.add_argument(
        "--preview-path",
        type=str,
        choices=["relative", "absolute"],
        default="absolute",
        help="Path style for the director prompt text sent to Kimi / placeholder (table always lists absolute, file:///, and simple relative).",
    )
    parser.add_argument(
        "--moonshot-api-key",
        type=str,
        default=None,
        help="Moonshot (Kimi) API key; defaults to env MOONSHOT_API_KEY. "
        "Startup also loads .env / .env.txt from the current directory (see _load_env_from_dotfiles). "
        "If unset, column 5 uses the director prompt text only (no API call).",
    )
    parser.add_argument(
        "--moonshot-base-url",
        type=str,
        default="https://api.moonshot.cn/v1",
        help="OpenAI-compatible base URL (default: https://api.moonshot.cn/v1; China: https://api.moonshot.cn/v1).",
    )
    parser.add_argument(
        "--moonshot-model",
        type=str,
        default="kimi-k2.5",
        help="Vision-capable model id (default: kimi-k2.5).",
    )
    parser.add_argument(
        "--moonshot-timeout",
        type=float,
        default=120.0,
        help="HTTP timeout seconds for each Kimi request (default: 120).",
    )

    args = parser.parse_args(argv)

    _load_env_from_dotfiles()

    workdir = Path.cwd()
    video_path = Path(args.video)
    if not video_path.is_file():
        # allow passing just filename in current dir
        video_path = (workdir / args.video)
    if not video_path.is_file():
        print(f"[error] Video not found: {args.video}", file=sys.stderr)
        return 2

    detected_ffmpeg = _ensure_ffmpeg_in_path(workdir)
    if detected_ffmpeg:
        print(f"[info] Detected ffmpeg: {detected_ffmpeg}")
    else:
        print("[info] ffmpeg.exe not found in current directory; assuming ffmpeg is available in PATH.")

    # Create analysis directory based on video name
    video_name = video_path.stem  # Get video name without extension
    # Use simple English name to avoid path issues
    analysis_dir = workdir / f"analysis_{video_name}"
    analysis_dir.mkdir(exist_ok=True)  # Create directory if it doesn't exist
    print(f"[info] Created analysis directory: {analysis_dir}")

    # Update paths to use the analysis directory
    shots_dir = analysis_dir / "shots"
    md_out = analysis_dir / f"{video_name}_storyboard.md"

    actual_shot_mode = args.shot_mode
    shots: List[Tuple[float, float, Path]] = []
    if args.shot_mode in ("scene", "hybrid"):
        print(f"[info] Detecting shot boundaries -> {shots_dir}/")
        scenes = detect_scenes_pyscenedetect(
            video_path=video_path,
            threshold=float(args.pyscene_threshold),
            min_scene_len=float(args.min_shot_len),
        )
        detector_name = "PySceneDetect"
        if scenes is None:
            detector_name = "FFmpeg scene filter"
            scenes = detect_scenes_ffmpeg(
                video_path=video_path,
                scene_threshold=float(args.scene_threshold),
                min_scene_len=float(args.min_shot_len),
            )
        print(f"[info] {detector_name} found {len(scenes)} shot range(s).")
        if args.shot_mode == "scene" or len(scenes) > 1:
            shots = extract_scene_keyframes(video_path=video_path, shots_dir=shots_dir, scenes=scenes)
            actual_shot_mode = f"scene/{detector_name}"
        else:
            print("[warn] Scene detection found too few ranges; falling back to fixed interval mode.")

    if not shots:
        actual_shot_mode = "interval"
        print(f"[info] Extracting frames every {args.interval}s -> {shots_dir}/")
        shots = extract_frames_opencv(video_path=video_path, shots_dir=shots_dir, interval_sec=float(args.interval))

    print(f"[info] Extracted {len(shots)} frame(s).")

    if args.skip_transcript:
        print("[info] Skipping Whisper transcription; report will use visual frames only.")
        segments = []
    else:
        print(f"[info] Transcribing with Whisper model '{args.whisper_model}'...")
        segments = transcribe_with_whisper(video_path=video_path, model_name=args.whisper_model, language=args.language)
        print(f"[info] Got {len(segments)} segment(s).")

    moonshot_key = args.moonshot_api_key or os.environ.get("MOONSHOT_API_KEY")
    kimi_max_shots = max(0, int(args.kimi_max_shots))
    has_moonshot_key = bool(moonshot_key and str(moonshot_key).strip())
    if ENABLE_AI_ANALYSIS and has_moonshot_key and kimi_max_shots > 0:
        print(
            f"[info] ENABLE_AI_ANALYSIS=True，将对前 {args.kimi_max_shots} 张截图调用 Kimi（其余行仍为导演 Prompt 占位）。"
        )
    elif ENABLE_AI_ANALYSIS and kimi_max_shots <= 0:
        print("[info] Kimi 分析张数为 0，本次不调用 Kimi API；报告会先生成镜头结构和待分析占位。")
    elif ENABLE_AI_ANALYSIS and not has_moonshot_key:
        print(
            "[warn] 已请求 Kimi 视觉分析，但未配置 MOONSHOT_API_KEY / --moonshot-api-key；报告会使用待分析占位。",
            file=sys.stderr,
        )
    else:
        print("[info] ENABLE_AI_ANALYSIS=False，不调用 Kimi API；报告会使用待分析占位。")

    print(f"[info] Generating storyboard markdown -> {md_out}")
    generate_storyboard_markdown(
        shots=shots,
        segments=segments,
        output_md_path=md_out,
        interval_sec=float(args.interval),
        preview_path_style=args.preview_path,
        moonshot_api_key=moonshot_key,
        moonshot_base_url=args.moonshot_base_url,
        moonshot_model=args.moonshot_model,
        moonshot_timeout=float(args.moonshot_timeout),
        kimi_max_shots=kimi_max_shots,
        source_video=video_path.name,
        shot_mode=actual_shot_mode,
    )

    print("[done] storyboard generated.")
    print(
        "请尝试在编辑器中按 Ctrl+Shift+V 查看，若仍不显示，请检查 "
        f"{shots_dir.as_posix()} 文件夹下是否确实存在图片文件。"
    )
    print(f"[info] Analysis results saved to: {analysis_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
