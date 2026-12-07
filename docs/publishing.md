# 准备与投稿

从已验收的成片开始。按[本地偏好](preferences.md)准备标题、分 P 顺序、封面、署名、来源和适用声明。准备稿或预览请求在提交前结束。

准备 B 站投稿封面时，优先从周边插画、游戏 CG、MV 或其他相关视频的干净截图、二创作品中，选最能代表这首歌的一张。挑图时看画面能否让人联想到这首歌对应的角色、剧情场景或歌词意象。专辑封面作为备选，仅在它比其他候选更贴合本曲，或缺少合适候选且专辑图本身能代表本曲时采用。

通常直接上传选定的原图或截图即可。投稿预览时核对实际显示的封面，避免平台自动截取带卡拉 OK 字幕的成片画面。

用户明确要求投稿时，确认目标账号，用用户已配置的客户端或平台创作中心提交。检查投稿副本的封装标签，对外只保留制作和作品相关信息。提交后读取实际稿件标识、审核状态、分 P 顺序和声明。连接中断时先核对稿件是否已创建，再决定是否重试。

需要进合集时，核对目标合集及完整小节顺序。按用户的账号偏好定位新稿，保留其他条目的相对顺序。完成后回读核对。

## 给已投稿件批量换源或插入分 P

先用 `bili upload status BV号` 读取当前 CID 和顺序。将完整顺序写入
`expected_cids`，在 `replace` 中指定要换源的旧 CID 和视频文件，
在 `insert_after` 中指定插入位置、标题和文件。插入位置按改稿前的
CID 定位。同一锚点后的新增分 P 按清单顺序排列。两种操作可单独使用。
视频和可选的纯文本 `description_file` 路径相对于清单文件。

```json
{
  "bvid": "BV1xxxxxxxxx",
  "expected_cids": [101, 102, 103],
  "replace": [
    {"cid": 101, "file": "on vocal.mp4"},
    {"cid": 102, "file": "off vocal.mp4"}
  ],
  "insert_after": [
    {"after_cid": 102, "title": "on vocal + midi visualizer", "file": "visualizer.mp4"}
  ],
  "description_file": "description.txt"
}
```

```sh
uv run scripts/bili_edit_parts.py parts.json
uv run scripts/bili_edit_parts.py parts.json --apply
```

默认只显示更新后的顺序。执行模式复用 `bili` 的登录状态，可用
`--line` 指定上传线路。脚本逐个上传新文件，每个文件完成后至少间隔
30 秒再开始下一个。其余分 P 保留原 CID，全部传完后一次提交稿件修改。
上传状态保存在清单旁的 `*.uploads.json` 中，可用 `--state` 指定其他路径。
续传时也会按上次写入回执的时间计算间隔。同一稿件一次只能运行一个改稿进程。
提交请求已发出时，重跑只回读并核对
实际稿件。改稿后用 `bili upload status BV号` 跟进审核状态。

## 调整 B 站合集内的稿件位置

用 `bili season list` 查看合集 ID 和小节 ID。稿件已加入目标小节后，从仓库根目录运行[稿件排序脚本](../scripts/bili_move_episode.py)。脚本复用本机 `bili` 的登录状态。最后一个参数是移动后的最终位置，从 1 开始；填小节的稿件总数即可移到末尾。

```sh
uv run scripts/bili_move_episode.py "$season_id" "$section_id" "$bvid" 3 --dry-run
uv run scripts/bili_move_episode.py "$season_id" "$section_id" "$bvid" 3
```

第一条预览当前位置和目标位置，第二条执行。稿件已在目标位置时直接返回。移动后脚本回读整个小节，核对每条稿件的顺序。
