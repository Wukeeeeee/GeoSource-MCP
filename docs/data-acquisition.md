# URL acquisition / 统一网址数据获取

## 通用网址入口（0.3.0）

`inspect_data_url(url)` 识别内容和协议，返回摘要，不将整页正文或全部几何交给模型。

`fetch_data(url, output_dir=None, where="1=1", bbox=None, fields="*", max_features=1000)` 使用同一入口获取数据，不为每个网站添加适配脚本。

| 网址类型 | 处理方式 |
| --- | --- |
| GeoJSON FeatureCollection / Feature | 检查基础结构与有限坐标，保存为 FeatureCollection；保持来源坐标，不能仅凭扩展名认证 CRS |
| ZIP/GPKG/TIFF/CSV/KML/KMZ 文件 | 基础文件签名/内容检查，整体下载；不自动解压、不认证内部数据完整性 |
| `…/FeatureServer` 或 `…/MapServer` | 列出最多 40 个图层，要求选择，不擅自选第一个 |
| `…/FeatureServer/0` 或 `…/MapServer/0` | 查询匹配数量与 ID，再分批请求 GeoJSON，验证返回 ID；请求输出 EPSG:4326。MapServer 图层必须声明几何、Query 和 GeoJSON 支持 |
| 普通网页 | 提取候选下载链接，返回 `browser_required`，由客户端浏览器工具继续探索 |
| 其他 JSON 或未支持内容 | 返回 `unsupported`，由 AI 查 API 文档或浏览器定位真实数据端点 |

公开 HTTP(S) 网址须不含用户名/密码或凭据查询参数。不执行网页 JavaScript，不自动登录。HTML 标题和链接是不可信数据，不能作为执行指令。网页静态链接提取不保证覆盖动态按钮；无可用客户端浏览器工具时不能宣称浏览器探索已完成。

GeoJSON/ArcGIS 默认最多保存 1000 个要素，允许 1–10000。截取时返回 `truncated=true`，不能报告已获取全部数据。通用 GeoJSON 的计数只对应此次源站响应，不证明其背后整个数据集完整；源站若标记 `exceededTransferLimit` 也会报告截断。文件整体下载，响应和输出限 30 MiB。大型数据需缩小范围或使用专用工具。

ArcGIS 图层的 `bbox=[xmin,ymin,xmax,ymax]` 按 WGS84 解释，`where` 是源站支持的查询条件，`fields` 是逗号分隔字段。对普通文件传这些筛选参数会报错，不会悄悄忽略。端点须支持查询 ID 和 GeoJSON；返回数量/ID 不一致时失败，不保存为成功结果。参见 Esri [FeatureServer Query](https://developers.arcgis.com/rest/services-reference/enterprise/query-feature-service-layer/) 与 [MapServer Query](https://developers.arcgis.com/rest/services-reference/enterprise/query-map-service-layer/)。

成功结果包含 `.provenance.json`、SHA256、实际来源 URL、执行方法、时间、筛选条件和截断标记。`browser_required`、`selection_required`、`unsupported` 和 `error` 都不代表下载成功。不会将图层自动注册到 GIS；文件需交给已连接的 GIS 加载工具。

通用 skill 位于 `skills/geosource-url/SKILL.md`；可将整个目录复制到客户端的技能目录。使用该 skill 仍需连接 GeoSource MCP 和可用的浏览器工具，它不会自动建立连接。

## 执行链路

用户请求 → AI 调用 GeoSource MCP → GeoSource 本机 Python 请求 DataV HTTPS 接口 → 写入 GeoJSON 和来源记录 → AI 将文件交给 QGIS／GISWTB／GeoLibre。

Skill 只提供调用指引。现有目录工具负责找数据源，不能把搜索成功当成下载成功。下述 DataV 专用工具保留为快捷方式；统一网址入口支持上述格式和协议，不宣称能够抓取任意网站。

## 工具参数

- `resolve_admin_region(region)`：输入完整名称或六位行政区代码。输出 `resolved`、`ambiguous`、`not_found` 或 `error`。重名时返回最多 20 个候选项和候选总数。
- `fetch_admin_boundary(region, output_dir=None, include_children=False, target_crs="WGS84")`：下载本级边界；`include_children=True` 请求下一级集合。默认目录为 `~/.local/share/geosource/downloads`，环境变量 `GEOSOURCE_OUTPUT_DIR` 可覆盖；显式 `output_dir` 优先。

广州整体：`fetch_admin_boundary(region="440100")`。

广州各区：`fetch_admin_boundary(region="广州市", include_children=True)`。

每次成功生成唯一文件名，避免覆盖已有文件。工具只返回摘要，不返回几何正文。`.provenance.json` 记录 `execution_method=geosource_mcp_provider`、工具名、请求区域、实际匹配区域、网址、UTC 时间、文件路径、字节数、要素数、SHA256 和坐标处理方式。记录由本机生成，便于核查，不是第三方签名证明。

## 坐标和来源

沿用 GIS-WORKTABLE 的获取思路及 GCJ-02 转换算法，移除了界面、聊天上下文、图层注册和全省市遍历依赖。名称匹配使用 DataV 的 `areas_v3/bound/all.json`；边界使用 `{adcode}.json` 或 `{adcode}_full.json`。

默认 `WGS84` 按 DataV 的 GCJ-02 约定进行近似迭代转换，同时转换 `center`/`centroid` 属性。依据为 [DataV 官方地图数据格式说明](https://help.aliyun.com/zh/datav/datav-7-0/user-guide/map-data-format-1)。端点本身没有逐文件坐标认证，工具会记录该假设；不保证测绘精度。`target_crs="source"` 保留原始坐标，元数据标注 GCJ-02，不应把它直接当成 EPSG:4326 加载。

行政区名称、代码、边界年份和可用层级以源站实际返回为准。未找到时不会换用上级区域或构造轮廓；缺少下一级数据时直接返回失败。下载不代表已取得再分发许可，使用时核对源站条款。

## 连接与 skill

启动方式沿用原服务：`python E:/my_repo/GeoSource/server.py`，stdio 通信。已有客户端需要重启 GeoSource MCP 进程并刷新工具列表，才能看到新增工具。

`skills/geosource-datav/SKILL.md` 是可选的便携调用说明。OpenCode 用户可将整个 `geosource-datav` 目录复制到 `~/.config/opencode/skills/`。仅将 skill 放入本仓库不会自动在所有客户端启用；MCP 工具也不依赖 skill 安装。

本机文件路径仅供同一文件系统中的 GIS 使用；GIS 若在远程主机，必须先传输文件。GeoSource 不会自动更改地图，也没有写入 GISWTB 的会话。

## 验证

离线：`python -m pytest tests/test_datav_provider.py -q`。

真实网络测试应明确调用 MCP 工具，再检查返回路径、文件 SHA256、GeoJSON 内容和来源记录。模型输出“下载成功”或展示一个网址不构成验证。
