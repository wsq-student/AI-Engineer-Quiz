# 交付说明

## 运行

需要 Python 3.10+ 和 uv；以下以 Windows PowerShell 为例，在仓库根目录执行：

```powershell
uv venv --python 3.12
uv pip install -e '.[dev]'
$env:KEEPSTACK_AI_ENABLED = 'false'
$env:KEEPSTACK_OCR_ENABLED = 'false'
$env:KEEPSTACK_HOST = '127.0.0.1'
uv run --no-sync python -m keepstack seed
uv run --no-sync python -m keepstack
```

在新的空数据目录首次运行一次 `seed`；打开 http://127.0.0.1:8000，使用演示账号 `admin` / `admin`。演示数据会生成 24 个素材和 3 个集合。重复运行 seed 可能重复创建集合，不建议在已有数据中重复执行。数据默认位于 `data/`，未纳入版本控制。

在页面 Library 中可输入关键词、选择集合和媒体类型，并在标签输入框中每行填写一个完整标签；支持组合包含和排除条件、时间排序、分页和下载 CSV。其他页面的素材详情可修改标题、描述和标签。

## 测试及数据

```powershell
$env:KEEPSTACK_AI_ENABLED = 'false'
$env:KEEPSTACK_OCR_ENABLED = 'false'
uv run --no-sync python -m pytest -q -rs -p no:cacheprovider
```

在 Windows、Python 3.14.4 中实测：**30 passed、2 skipped**。跳过的是原项目的本地图像识别模型测试和 Tesseract OCR 测试，分别因为未安装对应可选组件；另有 3 条依赖弃用警告。新增测试通过内存 SQLite 构造数据，覆盖组合筛选、同一标签包含并排除、多页和相同创建时间、时间升降序、非 active 素材、210 条结果的导出一致性、特殊字符、无匹配结果、鉴权以及修改后的搜索和导出。

浏览器中人工体验了登录、筛选和 CSV 下载；页面快速切换的请求参数和旧请求覆盖逻辑通过临时 JavaScript 检查，未提供浏览器端自动化测试。

## 实现取舍与限制

- 列表和 CSV 共用关键词筛选及排序条件；以创建时间排序时用素材 ID 作为稳定的次级排序键。列表每页 12 条；CSV 不应用分页。
- CSV 使用 UTF-8 BOM，`tags` 列是 JSON 字符串数组，例如 `["approved", "campaign"]`；标准 CSV 转义负责逗号、引号和换行。
- 列表与导出仅保证数据不变时一致，不提供跨请求快照。CSV 目前在内存中构造，超大结果集会增加内存占用；未实现异步导出。
- 侧栏统计是全部 active 素材的统计，不代表当前筛选结果。页面仅提供关键词搜索，原有语义搜索接口保留，但不属于本题验收范围。
- 标签输入按行分隔，适合含空格、逗号等字符的标签；名称本身含换行的标签无法通过该输入框完整表达。
- 未新增运行时组件；自动化测试使用项目原有 pytest 和 httpx 开发依赖。

## 交付信息

Fork: https://github.com/wsq-student/AI-Engineer-Quiz  
分支: `codex/asset-search-export`  
最终提交 SHA 可在仓库运行 `git rev-parse HEAD` 获取。
