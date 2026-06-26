# 分镜学习拆解工具

一个本地视频分镜学习工具，用来帮助创作者把视频拆成可阅读、可复盘、可模仿的镜头笔记。

适用人群：自媒体创作者、分镜学习者、AI视频创作者

它不是下载网页视频的爬虫工具，而是一个稳定的本地视频分析工作台：你可以通过导入视频，通过自己设置的API，让AI只能识别镜头段落，抽取代表画面，结合台词转写和视觉 AI 生成可供学习和脚本创作的分镜报告。

## 核心功能

- 本地网页操作台，无需命令行使用
- 拖拽导入视频到素材库
- 智能镜头识别，支持 FFmpeg scene filter 兜底
- 固定间隔抽帧模式，适合长镜头或镜头识别效果不稳定的视频
- Whisper 台词/旁白转写
- 自定义AI模型 视觉分析，支持控制分析张数以节省 token
- 输出 HTML 和 Markdown 分镜学习拆解报告
- 输出可编辑 Excel 分镜表，支持补充景别、构图、运镜、情绪、标签、图片名和个人备注
- 自动生成“模仿拍摄清单”，把每个镜头转成可执行的拍摄动作
- 可按 Excel 的“图片名”导出整理后的镜头图片文件夹和 zip 图片包
- 桌面快捷方式和自定义图标

## 目录说明

```text
AIPM_PROJECT_03_v2/
  pro_storyboard_analyst.py      核心分析引擎
  local_storyboard_ui.py         本地网页操作台
  start_storyboard_tool.py       无终端启动器
  启动分镜工具.vbs               备用双击入口
  assets/                        图标与视觉资产
  videos/                        导入的视频素材库
  outputs/                       预留输出目录
  docs/                          产品文档
  ffmpeg.exe                     视频处理依赖
  ffprobe.exe                    视频信息读取依赖
  .env.example                   API Key 示例
```

## 启动方式

推荐双击桌面快捷方式“分镜学习拆解工具”。

也可以手动运行：

```powershell
cd D:\AIproduct\AIPM_PROJECT_03_v2
python start_storyboard_tool.py
```

工具打开后访问：

```text
http://127.0.0.1:7861
```

## 使用流程

1. 打开工具。
2. 将视频拖入“导入素材库”区域，或选择已有本地视频。
3. 选择分析模式。
4. 如果只想先看镜头结构，将 Kimi 分析张数设为 0。
5. 点击“开始分析”。
6. 分析完成后打开 HTML、Markdown 或 Excel。Excel 更适合继续编辑、打标签和整理镜头素材。

## 分析模式

- 混合模式：默认推荐。先尝试智能镜头识别，效果不足时回退到固定间隔抽帧。
- 智能镜头识别：适合剪辑点明显的视频。
- 固定间隔抽帧：适合长镜头、慢运动、镜头变化不明显的视频。

## API Key

不要把真实 API Key 提交到作品仓库。

复制 `.env.example` 为 `.env.txt`，并填入（举例）：

```text
MOONSHOT_API_KEY=your_real_key
```

## 输出位置

每个视频会生成独立分析目录：

```text
analysis_视频名/
  shots/
  视频名_storyboard.html
  视频名_storyboard.md
  视频名_storyboard.xlsx
  exported_shots/
  视频名_shots.zip
```

## 当前边界

- 不做网页链接视频抓取，避免反爬、登录、版权和稳定性问题。
- 视觉 AI 目前按代表帧分析，不是逐帧理解完整视频。
- 镜头识别对硬切效果较好，对慢推、长镜头和渐变转场需要调参或使用固定间隔模式。
