# 及时雨词汇 Anki 数据包

将纸质词汇书扫描页数字化为结构化词库，并生成可直接导入 Anki 的 `.apkg` 数据包。

## 目录结构

- `pages/`：366 页原始扫描图，按 `<字母>-<页码> <起止词>.jpg` 归档
- `words/`：26 个按首字母拆分的词条 JSON
- `apkg/`：1 个汇总数据包 `001-366 a an-zoo.apkg`（内含全部 37 个页段牌组，共 8420 张卡片）；旧版 37 个分页包保留原样不再更新
- `tools/`：`build_apkg.py` 生成汇总数据包，`check_apkg.py` 校验词库与汇总包，`note_guids.json` 保存卡片 GUID 以便导入时原地更新
- `docs/`：数字化操作规程、Anki 数据包生成规程、主指令手册与疑似问题清单

## 使用

直接导入 `apkg/001-366 a an-zoo.apkg` 即可，牌组位于：

```
及时雨::<页段>
```

页段两端补足三位，例如 `001-010`、`091-100`、`181-190`；最后一个页段为 `361-366`。

### 词组合并与首字母提示

- 中文释义相同的词组卡合并为一张：英文用 ` / ` 连接，`WordID` 用逗号写入多个词条的 UUID。
- 中文释义相近但不宜合并的词组卡各自保留，并在中文末尾加上宿主词条首字母提示，例如 `忙于…… (b)`、`正忙于…… (m)`。

仓库内保留了已生成的 `apkg/` 产物。旧版 37 个分页包已冻结，不会随词库更新；新汇总包通过 `tools/note_guids.json` 复用既有笔记 GUID，导入已有牌组时可原地更新并保留复习记录。

## 重新生成与校验

```bash
uv venv .venv
uv pip install --python .venv/bin/python anki zstandard

.venv/bin/python tools/build_apkg.py
.venv/bin/python tools/check_apkg.py
```

详细流程见 [词汇手册数字化操作规程](docs/词汇手册数字化操作规程.md) 与 [Anki数据包生成规程](docs/Anki数据包生成规程.md)。
