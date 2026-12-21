# 及时雨词汇 Anki 数据包

将纸质词汇书扫描页数字化为结构化词库，并生成可直接导入 Anki 的 `.apkg` 数据包。

## 目录结构

- `pages/`：366 页原始扫描图，按 `<字母>-<页码> <起止词>.jpg` 归档
- `words/`：26 个按首字母拆分的词条 JSON
- `apkg/`：37 个数据包（每 10 页一包，共 8549 张卡片）
- `tools/`：`build_apkg.py` 生成数据包，`check_apkg.py` 校验词库与数据包
- `docs/`：数字化操作规程、Anki 数据包生成规程、主指令手册与疑似问题清单

## 使用

直接导入 `apkg/` 下的数据包即可，牌组位于：

```
​​School::​​​英语::及时雨词汇::<页段>
```

页段两端补足三位，例如 `001-010`、`091-100`、`181-190`。

仓库内直接保留了已生成的 `apkg/` 产物。脚本每次重新生成都会使用新的随机 GUID 与时间戳，无法逐字节复现仓库中的文件，因此发布时请以仓库内文件为准。

## 重新生成与校验

```bash
uv venv .venv
uv pip install --python .venv/bin/python anki zstandard

.venv/bin/python tools/build_apkg.py
.venv/bin/python tools/check_apkg.py
```

详细流程见 [词汇手册数字化操作规程](docs/词汇手册数字化操作规程.md) 与 [Anki数据包生成规程](docs/Anki数据包生成规程.md)。
