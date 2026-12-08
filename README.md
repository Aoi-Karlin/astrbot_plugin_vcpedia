# VCPedia 中V百科助手

[VCPedia（中文VOCALOID百科）](https://vcpedia.cn) 查询插件，为中文 V 家主题的 AstrBot 机器人提供歌曲、虚拟歌手、今日寿星、荣誉曲、助攻榜与随机推荐功能。

> **当前状态：已安装到服务器 AstrBot（v0.5.0），本地目录为源目录/开发副本。**
> 本地源目录：`D:\astrbot_plugin_vcpedia`；服务器安装位置：`D:\AstrBot-4.6.1\data\plugins\astrbot_plugin_vcpedia`。
>
> 目标环境：AstrBot 4.29.4（已按该版本的插件 API 与 `GreedyStr` 指令参数实现并测试）。当前版本 `v0.5.0`。

---

## ✨ 功能

| 功能 | 说明 |
| --- | --- |
| 🎵 歌曲资料卡 | 演唱、UP主/P主、投稿时间、殿堂/传说/神话荣誉、bilibili 实时播放与点赞、简介 |
| 🎤 虚拟歌手资料卡 | 所属企划、引擎、别号、生日倒计时、身高年龄、发色瞳色、声源、代表色、收录歌曲数、简介 |
| 🎼 P主资料卡 | B站主页、别称、生日/出身、活跃年份、风格、殿堂/传说/神话荣誉曲数量、代表作、简介 |
| 📅 今日 V 家 | 今日生日的虚拟歌手（含相关人士）+ 今天在 VCPedia 有记录的投稿曲 |
| 🏆 荣誉曲 | 各引擎殿堂曲 / 传说曲 / 神话曲数量统计；神话曲完整名单 |
| 🎯 助攻榜 | 距 10万 / 100万 / 1000万 播放还差一点的曲目；播放量实时刷新 + 后台自动维护候选池 |
| 🎲 随机 | 按各引擎殿堂曲数量加权随机一首名曲；或随机一位虚拟歌手 |
| 🔍 搜索 | VCPedia 条目搜索（结果带摘要） |
| 📊 中V周刊 | 周刊虚拟歌手中文曲排行榜榜单图片（Pillow 渲染，带封面、播放与得分） |
| 🤖 LLM Tools | 九个工具供天依 Agent 主动调用（歌曲/歌手/P主/今日/荣誉/助攻/周刊/随机/搜索） |

数据来自 VCPedia 的 MediaWiki Action API；bilibili 播放量、助攻榜实时数据使用 VCPedia 页面同款的 B 站数据收集器，接口失败时自动降级，不影响主体功能。

---

## 💬 指令

指令组为 `v家`（别名 `vc`），以服务器当前的 `wake_prefix = "!"` 为例：

| 指令 | 别名 | 说明 |
| --- | --- | --- |
| `!v家 歌曲 <歌名>` | `song` / `歌` | 歌曲资料卡 |
| `!v家 歌手 <名字>` | `singer` / `角色` | 虚拟歌手资料卡 |
| `!v家 P主 <名字>` | `producer` / `p主` / `创作者` | P主/创作者资料卡：B站、荣誉曲、代表作 |
| `!v家 今日` | `today` | 今日寿星 + 今日投稿曲 |
| `!v家 荣誉 [神话]` | `honor` / `殿堂` | 荣誉曲统计；加「神话」看名单 |
| `!v家 助攻 [殿堂/传说/神话]` | `assist` | 助攻榜：距下一级荣誉还差一点的曲目 |
| `!v家 周刊 [期数\|上期]` | `weekly` | 中V周刊榜单图片（默认最新一期） |
| `!v家 随机 [角色]` | `random` | 随机殿堂曲；加「角色」随机歌姬 |
| `!v家 搜索 <关键词>` | `search` | 搜索 VCPedia 条目 |
| `!v家 帮助` | `help` | 指令帮助 |

> 输了不存在的 `vc` / `v家` 指令时，插件会直接回一条「没有这个指令」的错误提示并列出可用指令，
> 不会把这条消息当成普通聊天交给 LLM（见 `cmd_unknown_vc` 兜底处理器）。
> 只发 `vc` / `v家` 时仍会显示指令树（框架行为）。

### 示例（真实输出）

**歌曲**

```text
!v家 歌曲 千年食谱颂

🎵 《千年食谱颂》
· 演唱：洛天依
· UP主：平安夜的噩梦／H.K.君
· 投稿：2012年7月13日
· 荣誉：VOCALOID中文传说曲 / VOCALOID中文殿堂曲
· 播放：224.3万（bilibili 实时）｜赞 4.2万
· bilibili：https://www.bilibili.com/video/av308040
· niconico：https://www.nicovideo.jp/watch/sm18334517
· 百科：https://vcpedia.cn/千年食谱颂

📖 《千年食谱颂》是H.K.君制作，洛天依声库发售之前VOCALOID CHINA官网的试听曲目之一……
```

**虚拟歌手**

```text
!v家 歌手 洛天依

🎤 洛天依
· 所属：Vsinger（原VOCALOID-CHINA）
· 引擎：VOCALOID / ACE Studio / X Studio
· 别号：洛神、洛殿、世界第一的吃货殿下、洛佬、阿8
· 生日：7月12日（还有 229 天）
· 身高：156cm｜年龄：15岁
· 发色：灰｜瞳色：绿
· 声源：山新、鹿乃（V4日语）
· 代表色：天依蓝（66CCFF）
· 收录歌曲：4356 首（VCPedia）
· 百科：https://vcpedia.cn/洛天依

📖 洛天依（日语：洛天依（ルォ・テンイ）；英语：Luo Tianyi）是Vsinger……虚拟歌手软件角色制品之一。
```

**P主**

```text
!v家 P主 ilem

🎼 P主 · ilem
· 别称：教主、一列姆
· 生日：1993年9月10日｜出身：黑龙江 齐齐哈尔
· 活跃：2014年8月至今｜风格：曲风多样
· 合作团体：DC次元裂缝社、聆语社、捂脸社
· B站：https://space.bilibili.com/3379951
· 荣誉曲：殿堂 52 首（其中传说 37 / 神话 3）
· 代表曲：《勾指起誓》（神话）、《苍蝇》（神话）、《达拉崩吧》（神话）……
· 百科：https://vcpedia.cn/ilem

📖 ilem是2014年8月在bilibili出道的VOCALOID原创音乐作者……
```

> P主 数据来自 VCPedia 的「List:创作者列表/P主」+ 各引擎中文荣誉曲分类中的 `UP主` 字段统计，
> 由 `producers.json` 提供；后台重建助攻榜数据时会顺带刷新（也可以手动跑
> `python scripts/build_assist.py --producers-only`）。

**今日**

```text
!v家 今日

📅 今日V家 · 11月25日 周三
🎂 今天没有记录在案的虚拟歌手生日
🎵 今日投稿的歌曲（收录 14 首，随机看看）
· 不休独舞
· 皆无
· 溺
· 乒乓-我们的语言
· The Sapphire
🔗 全部：https://vcpedia.cn/Category:11月25日投稿的音乐作品
（数据来自 VCPedia 中文V家百科）
```

**荣誉曲**

```text
!v家 荣誉

🏆 中文V家荣誉曲统计
· VOCALOID：殿堂 1970｜传说 233｜神话 9
· ACE Studio：殿堂 668｜传说 101｜神话 1
· Synthesizer V：殿堂 558｜传说 114｜神话 4
· X Studio：殿堂 109｜传说 15
· UTAU：殿堂 57｜传说 5
· DiffSinger：殿堂 2｜传说 1
· DeepVocal：殿堂 4
· Sharpkey：殿堂 7
· MUTA：殿堂 5
· VocalSharp：殿堂 1
（殿堂曲 10万+ 播放，传说曲 100万+，神话曲 1000万+）
发送「荣誉 神话」可查看神话曲完整名单
```

**助攻榜**

```text
!v家 助攻

🎯 殿堂助攻榜（8万–10万，还差一点就到殿堂）
1. 《落水狗》 9.8万（还差 1,735）
   https://www.bilibili.com/video/av117366943913307
2. 《A.k.u.k.a.m.a》 9.7万（还差 3,043）
   https://www.bilibili.com/video/av115313345563255
3. 《理想、现实与被抛弃的梦》 9.4万（还差 5,976）
   https://www.bilibili.com/video/av117098542012157
（数据：11-25 12:30｜实时刷新；来源 VCPedia 的 B 站数据收集器）
发送「助攻 殿堂 / 传说 / 神话」查看其他等级
```

```text
!v家 助攻 传说

🎯 传说助攻榜（80万–100万，还差一点就到传说）
1. 《卡路里》 99.7万（还差 3,239）｜VOCALOID
   https://www.bilibili.com/video/av28725520
2. 《请扼杀我的蔷薇花》 99.2万（还差 7,571）｜ACE
   https://www.bilibili.com/video/BV14y411v7YC
……
```

> 殿堂助攻的候选来自最近 16 期「周刊虚拟歌手中文曲排行榜」；传说/神话助攻覆盖 VCPedia 上各引擎全部中文殿堂/传说曲分类。播放量实时刷新失败时自动回退到快照。

**中V周刊**

```text
!v家 周刊

[图片] 1000×2288 的榜单图：标题 #746、发布时间与统计区间、
       前 20 名（封面 + 名次 + 曲名 + 播放 + 得分）、SUPER HIT 区、数据来源
```

图片下方附的文字摘要（LLM Tool 返回 / 图片失败时降级）：

```text
📊 周刊虚拟歌手中文曲排行榜 #746
发布：2026-11-22 08:00:00
统计区间：2026年11月14日 3:00 — 2026年11月21日 3:00
B站：https://www.bilibili.com/video/av117656317335954/

1. 【洛天依原创/初投稿】《譬如我》| 可那些没有天赋的人呢？（播放 48.5万｜得分 208.7万）
2. 【重音テト·洛天依·言和·乐正龙牙】三是无应神（播放 21.5万｜得分 37.9万）
……

★ SUPER HIT
· 【星尘/诗岸/原创摇滚】反乌托邦 ×34（播放 15.5万）
```

也支持 `!v家 周刊 740`（指定期数）和 `!v家 周刊 上期`（上一期）。

**随机**

```text
!v家 随机

🎲 随机殿堂曲 《分裂症－a∈A－》
· 演唱：海伊、星尘
· UP主：Evalia
· 投稿：2018年11月17日
· 荣誉：UTAU中文殿堂曲 / VOCALOID中文殿堂曲
· 播放：16.1万（bilibili 实时）｜赞 7020
· bilibili：https://www.bilibili.com/video/av35987447
· 百科：https://vcpedia.cn/分裂症

📖 《分裂症－a∈A－》是奶牛组出品、Evalia于2018年11月17日投稿至bilibili的VOCALOID&UTAU中文原创歌曲……
```

---

## 🤖 LLM Tools

天依 Agent 可以自动调用：

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `vcpedia_song_info` | `title` | 歌曲资料卡 |
| `vcpedia_character_info` | `name` | 虚拟歌手/角色资料卡 |
| `vcpedia_producer` | `name` | P主/创作者资料卡（B站、荣誉曲、代表作） |
| `vcpedia_today` | — | 今日寿星 + 今日投稿曲 |
| `vcpedia_honor_stats` | `level`（可选「神话」） | 荣誉曲统计 / 神话曲名单 |
| `vcpedia_assist` | `level`（可选「殿堂/传说/神话」） | 助攻榜：距下一级荣誉还差一点的曲目 |
| `vcpedia_weekly` | `issue`（可选期数/「上期」） | 中V周刊榜单文字摘要 |
| `vcpedia_random_song` | — | 随机殿堂曲 |
| `vcpedia_search` | `query` | VCPedia 搜索 |

工具返回纯文本，包含 VCPedia 页面链接，便于 Agent 在回答里注明出处。

---

## ⚙️ 配置（`_conf_schema.json`）

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `api_url` | `https://vcpedia.cn/api.php` | VCPedia API 地址 |
| `site_url` | `https://vcpedia.cn` | 用于拼接分类页链接 |
| `request_timeout` | `10` | API 超时（秒） |
| `user_agent` | `AstrBotVCPediaTools/0.2.0 (...)` | 建议改成带联系方式的 UA |
| `cache_ttl` | `600` | 内存缓存时间（秒） |
| `max_summary_length` | `220` | 资料卡简介最大字符数 |
| `search_limit` | `5` | 搜索返回条数 |
| `today_sample_size` | `5` | 今日投稿曲展示数量 |
| `bilibili_stats` | `true` | 是否查询 bilibili 实时播放量 |
| `bilibili_timeout` | `5` | bilibili 接口超时（秒） |
| `assist_refresh_views` | `true` | 助攻榜指令内是否实时刷新展示条目的播放量 |
| `assist_top_n` | `10` | 助攻榜每条指令展示条数 |
| `assist_refresh_count` | `40` | 指令内一次刷新的候选条数 |
| `assist_refresh_interval` | `300` | 指令内播放量缓存时间（秒） |
| `assist_collector_url` | VCPedia 收集器地址 | B 站数据收集器地址 |
| `assist_collector_timeout` | `10` | 收集器超时（秒） |
| `assist_auto_refresh` | `true` | 后台自动维护助攻榜（准实时） |
| `assist_bg_interval_minutes` | `30` | 后台刷新间隔（分钟） |
| `assist_hot_refresh_count` | `200` | 每次后台刷新多少个近门槛候选 |
| `assist_rebuild_hours` | `24` | 自动重建候选池的间隔（小时） |
| `assist_rebuild_workers` | `3` | 重建候选池时收集器并发批次数 |
| `assist_bg_start_delay` | `60` | 插件加载后延迟多久开始后台维护（秒） |
| `weekly_base_url` | `https://www.evocalrank.com` | 中V周刊数据源（eVocalRank） |
| `weekly_top_n` | `20` | 周刊图片展示曲目数（1~30） |
| `weekly_with_covers` | `true` | 周刊图片是否带封面缩略图 |
| `weekly_cache_ttl` | `600` | 周刊数据缓存时间（秒） |
| `weekly_timeout` | `15` | 周刊数据/封面请求超时（秒） |

---

## 📦 安装记录

**已于 2026-11-25 安装/升级到服务器（192.168.1.145）的 AstrBot 4.29.4，当前为 v0.5.0：**

1. 插件已复制到 `D:\AstrBot-4.6.1\data\plugins\astrbot_plugin_vcpedia`；
2. 通过 Dashboard 的 `/api/plugin/reload` 热重载（无需重启 AstrBot），插件状态 `activated: true`、版本 `v0.5.0`；
3. 插件配置已自动生成于 `D:\AstrBot-4.6.1\data\config\astrbot_plugin_vcpedia_config.json`，
   其中 `user_agent` 已设置为带联系方式的版本，助攻榜后台维护默认开启；
4. 已在 webchat 会话里实测 `!v家 帮助 / 歌曲 / 歌手 / P主 / 今日 / 助攻 / 周刊 / 随机 角色` 均正常返回；
   `!v家 周刊` 返回的是打包好的榜单图片（1000×2288，带封面/名次/播放/得分/SUPER HIT）；
   服务器上已实际生成第 746、740 两期图片（约 450KB/张）；
5. 输入不存在的 `vc` / `v家` 子指令（如 `!vc 不存在`）时，插件会回错误提示，不再当作聊天交给 LLM；
6. 助攻榜后台任务已在服务器日志中确认工作：
   插件加载约 60 秒后开始后台维护，每 30 分钟刷新 200 个近门槛候选的播放量，
   实测日志出现“助攻榜后台刷新了 200 个候选的播放量”。

以后更新插件时，把本地文件同步到上述服务器目录，再在 Dashboard 插件管理里点「重载」即可。

> 服务器上的 `data/plugins/astrbot_plugin_vcpedia` 不含 `tests/`（测试保留在本地源目录）。

---

## 🗂 项目结构

```text
astrbot_plugin_vcpedia/
├── main.py                 # AstrBot 插件入口：指令 + LLM Tools + 查询编排
├── vcpedia_client.py       # VCPedia MediaWiki API 异步客户端（aiohttp + TTL 缓存）
├── wiki_parser.py          # wikitext 解析：模板/信息框/分类/纯文本
├── cards.py                # 查询结果 -> 聊天纯文本资料卡
├── assist.py               # 助攻榜快照读取与排版
├── assist_builder.py       # 助攻榜候选池构建（插件后台任务与脚本共用）
├── collector.py            # 助攻榜实时播放量刷新（B 站数据收集器）
├── weekly.py               # 中V周刊数据读取 + Pillow 图片渲染
├── producers.py            # P主 列表解析、荣誉曲统计与运行时加载
├── bilibili.py             # 可选：bilibili 实时播放/点赞
├── data/
│   ├── characters.json     # 本地角色/生日/别名数据（由脚本生成）
│   ├── assist.json         # 助攻榜快照（由脚本/后台任务生成）
│   └── producers.json      # P主 数据（由脚本/后台任务生成）
├── scripts/
│   ├── build_characters.py # 重新生成 characters.json（访问 VCPedia）
│   └── build_assist.py     # 命令行重建 assist.json / producers.json（平时由插件后台自动重建）
├── tests/                  # pytest 单元测试 + 在线集成测试 + API fixtures
├── _conf_schema.json
├── metadata.yaml
├── logo.png
├── requirements.txt
└── pytest.ini
```

### 角色/生日数据

`data/characters.json` 由 `scripts/build_characters.py` 生成：

- 收录 VCPedia 上 19 个引擎「XX角色」分类共 **252** 个虚拟歌手/角色，其中 **168** 个有生日；
- 另有 **7** 个链入 `Template:生日祝福` 的 V 家相关人士（声源、P主等）；
- 同时生成 642 条别名索引，所以 `歌手 天依`、`歌手 阿绫` 也能命中。

生日/角色增删后重新生成：

```bash
python scripts/build_characters.py
```

### P主 数据

`data/producers.json` 由 `assist_builder.build_producers()` 生成（完整重建助攻榜时自动执行，
也可以单独运行）：

- P主 名单来自 VCPedia 的 `List:创作者列表/P主`（约 237 位，含别称、B站 UID、简介）；
- 荣誉曲统计来自各引擎「中文殿堂/传说/神话曲」分类下歌曲信息框的 `UP主` 字段；
- 只有列表里的 P主 才会计入（避免把歌手、社团、官方账号的 UP主 当成 P主）；
- 殿堂数包含传说/神话（VCPedia 分类是嵌套的），所以卡片显示为「殿堂 52 首（其中传说 37 / 神话 3）」；
- 数据文件约 40KB，插件启动时加载，后台重建助攻榜时顺带刷新。

单独重建：

```bash
python scripts/build_assist.py --producers-only
```

### 助攻榜数据与实时性

`data/assist.json` 里保存两类信息：

- **entries**：当前落在助攻区间内的榜单；
- **candidates**：完整的候选池（含播放量），插件后台会持续刷新。

候选来源：

- **殿堂助攻**：最近 16 期「周刊虚拟歌手中文曲排行榜」里播放量尚未到 10 万的曲目；
- **传说助攻**：VCPedia 各引擎「中文殿堂曲」分类中、尚未进入「传说曲」的曲目；
- **神话助攻**：各引擎「中文传说曲」分类中、尚未进入「神话曲」的曲目；
- 播放量来自 VCPedia 页面 `{{BilibiliCount}}` 同款的 B 站数据收集器（批量、带缓存与频率限制）。

**为什么不是每次指令都全量实时抓取？**
助攻候选池有三千多首，全量扫一遍需要十几分钟、一百多次收集器批量请求，
放进聊天指令会让每条消息等待很久，也会给 VCPedia 的收集器造成不必要的压力。
因此插件的做法是「指令内实时 + 后台准实时」：

1. **指令内实时**：每次查询时，对当前榜单前 40 条实时刷新播放量（1~3 次批量请求，失败回退快照），
   所以展示的数字是当下的；
2. **后台热刷新**：默认每 30 分钟刷新 200 个“接近门槛”候选的播放量，
   一首歌跨过门槛/进入区间后最多半小时就会出现在榜单里；
3. **后台自动重建候选池**：默认每 24 小时从 VCPedia 重新整理一次候选
   （约十几分钟，在后台线程进行，不影响指令响应），不需要手动运行脚本。

相关配置：`assist_auto_refresh` / `assist_bg_interval_minutes` /
`assist_hot_refresh_count` / `assist_rebuild_hours`，见上面的配置表。
想更“实时”可以把后台间隔调到 10 分钟、重建间隔调到 6 小时（收集器请求量会相应增加）。

手动重建（可选，主要用于首次生成或调试）：

```bash
python scripts/build_assist.py                # 默认窗口 20%、每级留 60 条、扫 16 期周刊
python scripts/build_assist.py --issues 8 --top 40 --margin 15
python scripts/build_assist.py --dry-run      # 只看候选数量，不请求收集器
```

### 中V周刊数据

周刊数据直接来自 [eVocalRank](https://www.evocalrank.com)（周刊网页版）发布的静态 JSON：

- 最新一期：`/data/info/latest.json`；历史期数：`/data/rank_data/{期数}.json`（目前有 520~746 期）；
- 每期包含 `main_rank`（1~30 名）、`second_rank`（31~110 名）、`super_hit`、`pick_up` 等字段，
  以及 B 站视频号、封面缩略图、播放/得分/收藏等数据；
- 插件用 Pillow 在本地画图（1000px 宽、可配 top_n），封面缩略图会并发下载并缓存 6 小时；
- 周刊图片生成失败时自动降级为文字摘要，不会报错刷屏；
- 周刊每周更新一次，所以数据默认缓存 600 秒，图片按需生成（指令触发时才渲染）。

图片效果：标题栏（期数、发布时间、统计区间）→ 榜单行（封面、名次、曲名、播放、得分）→
SUPER HIT 区 → 数据来源/生成时间。渲染不需要外部文转图服务，服务器上也不需要额外的浏览器。

### 请求策略

- 每个指令最多 1~3 次 VCPedia API 请求；
- 页面/搜索/分类结果带 600 秒内存缓存（可配置）；
- 助攻榜：指令内最多 2~3 次收集器批量请求（每次最多 20 个视频号），300 秒缓存；
  后台每 30 分钟约 10 批、每 24 小时一次全量重建（默认配置）；
- 周刊：每次最多 1 次数据请求 + 1 批封面请求（≤20 张，带缓存）；
- User-Agent 可配置，遵循 MediaWiki API 礼仪；
- 所有网络异常都转换为可读错误，不会让插件崩溃。

---

## 🧪 测试

```bash
cd D:\astrbot_plugin_vcpedia
# 使用 AstrBot 的 Python 环境（已安装 astrbot / aiohttp / pytest）
D:\AstrBot-4.29.4\.venv\Scripts\python.exe -m pytest -q
```

结果：`130 passed, 7 skipped`（跳过项为默认关闭的在线测试；开启在线测试后为 `137 passed`）。

> `tests/conftest.py` 会把 `ASTRBOT_ROOT` 指向系统临时目录，避免 pytest 导入 AstrBot 时在插件目录里生成 `data/cmd_config.json` 等运行时文件。

在线集成测试（需要能访问 VCPedia 与 bilibili）：

```powershell
$env:VCPEDIA_LIVE = "1"
D:\AstrBot-4.29.4\.venv\Scripts\python.exe -m pytest tests\test_live_vcpedia.py -q
Remove-Item Env:\VCPEDIA_LIVE
```

测试覆盖：

- wikitext 模板/信息框/分类/正文解析；
- 歌曲卡（标准 `{{VOCALOID_Songbox}}` 页面 + 无模板的老页面回退）；
- 角色卡、今日卡、荣誉统计、神话曲名单、搜索、消歧义提示；
- P主：列表解析、别名/条目解析、荣誉曲汇总（嵌套等级去重）、资料卡排版、未知指令兜底；
- 助攻榜：快照读取、等级规范化、区间过滤、排版、收集器批量请求与缓存；
- 客户端请求参数、缓存、错误包装；
- 周刊：数据解析、请求缓存、文字摘要、Pillow 图片渲染；
- 中文指令组、别名、`GreedyStr` 贪婪参数、缺参提示；
- 插件元数据、配置 Schema、LLM 工具注册、插件实例化。

---

## ⚠️ 已知限制

- 依赖 VCPedia 条目的模板/分类约定（`{{VOCALOID_Songbox}}`、`{{人物信息}}`、`XX中文殿堂曲` 分类等），站点结构大幅调整时需要同步修改解析逻辑；
- 极老的歌曲页面可能没有信息框，只能靠分类 + 正文回退，字段会少一些；
- 「今日投稿曲」只统计 VCPedia 已收录的页面，不代表当天全部投稿；
- 助攻榜的**殿堂助攻**候选来自最近若干期周刊，未上榜但慢慢爬到 10 万的老曲可能不在池里；
  传说/神话助攻覆盖 VCPedia 中文荣誉曲分类中的全部曲目；
- 助攻榜是「指令内实时 + 后台准实时」而不是每指令全量直播：
  一首歌进入区间/跨过门槛最迟约后台刷新间隔（默认 30 分钟）后出现在榜单，
  候选池最迟约重建间隔（默认 24 小时）后更新；把间隔调小可以提高实时性，
  但会相应增加对 VCPedia 收集器的请求；
- 助攻榜播放量依赖 VCPedia 的 B 站数据收集器（非正式公开 API）：请求过多会被限频，
  因此按小批量 + 重试 + 缓存处理，后台也不会高频全量扫描；
- 中V周刊数据来自 eVocalRank（周刊网页版）的公开静态 JSON，属于第三方数据源；
  如果对方改版/换目录，需要同步调整 `weekly_base_url` 或解析逻辑；
- 周刊图片使用服务器上的中文字体（Windows 下是微软雅黑）；如果运行环境没有中文
  字体，图片里的汉字可能显示为方框。B 站标题里的 emoji 会被自动去掉；
- bilibili 播放量接口为公开 web 接口，频繁请求可能被限流（已做 300 秒缓存与失败降级）；
- P主 数据来自 VCPedia 的创作者列表 + 歌曲页 `UP主` 字段；没被列表收录的 P主
  仍然可以查（运行时会去 VCPedia 搜页面），但卡片的荣誉曲统计会缺省；
- 歌词、专辑详情等暂未实现，可作为下一步扩展。

---

## 📄 版权与致谢

- 数据来自 [VCPedia 中文VOCALOID百科](https://vcpedia.cn)，页面内容版权归 VCPedia 编辑者所有，本插件仅作查询与引用，并在输出中保留原页面链接；
- 基于 [AstrBot](https://github.com/AstrBotDevs/AstrBot) 插件框架；
- 接口参考同目录的 `astrbot_plugin_mediawikitools`（VCPedia API 配置位于其 `sites` 白名单）。







