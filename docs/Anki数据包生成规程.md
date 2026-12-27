# Anki 数据包生成规程

词汇库（`words/*.json`）到 Anki `.apkg` 的完整流程与约定。

---

## 一、工具与环境

| 项 | 说明 |
|---|---|
| 解释器 | 项目内 `.venv`（`uv venv .venv` 创建） |
| 依赖 | `anki`（官方 Python 包，含 Rust 后端与导出器）、`zstandard`（读回校验用） |
| 构建脚本 | `tools/build_apkg.py` |
| 校验脚本 | `tools/check_apkg.py` |
| 输出目录 | `apkg/`（汇总包；旧版分页包冻结保留） |
| 审阅目录 | `.review/`（构建前先落的纯文本） |

安装：

```bash
uv venv .venv
uv pip install --python .venv/bin/python anki zstandard
```

---

## 二、牌组与汇总包

### 页码分段

汇总包内部按 **10 页** 一个牌组，起点是 **1、11、21……**，即：

```
181-190   191-200   201-210   211-220   221-230
```

分段函数：

```python
def _span_start(page):
    return ((page - 1) // SPAN) * SPAN + 1
```

### 归属规则

**以 JSON 里每个词条的 `page` 字段为准**，不看图片顺序、不看字母。

一个页段一个牌组：**同一页段内的不同字母合并**（如 L 和 K 同在 181-190），
不因为首字母不同而拆开。尚未收全或主动排除的页段写入 `SKIP_SPANS` 跳过（当前为 `[]`，171–180 已收齐并解除跳过）。

- `page` 是主词**首次出现**的位置
- 跨页续写的词条只属于首次出现的那一段
- 同一字母可能跨多个包，多个字母也可能落在同一个包

### 文件名与分包

全部页段打进**一个**汇总包：

```
001-366 a an-zoo.apkg
```

历史版本按页段拆成的 37 个分包继续原样保留在 `apkg/` 中，**不再更新、不再生成**；
需要重新交付时运行 `tools/build_apkg.py` 只会重写这个汇总包。

汇总包命名规则仍为 `<lo>-<hi> <首词>-<末词>.apkg`，其中首末词取全书按 `(page, word)` 排序后的第一条与最后一条：

```
<lo>-<hi> <首词>-<末词>.apkg
例：181-190 lab-life.apkg
```

页段两端的数字均补足三位，不足三位时前面补 0（如 `001-010`、`091-100`、`101-110`），
以便按字典序排序时与三位数的页段顺序一致。

首末词取该区间内按 `(page, word)` 排序后的第一条与最后一条，再经 `_slug()` 处理：

```python
def _slug(word):
    w = word.replace('/', '_').replace('(', '').replace(')', '')
    return re.sub(r'[,.]', '', w).strip() or 'na'
```

文件名**不含字母**，字母只体现在牌组名里。

**命名与校验是两套判定，不要互相校验**：

| 用途 | 依据 |
|---|---|
| 归档文件名 `pages/<字母>-<page> <sw>-<ew>.jpg` | 依据**页眉印刷的起止词**（版面顺序） |
| 交付包文件名 `<lo>-<hi> <首词>-<末词>.apkg` | 依据 **JSON 里 `(page, word)` 排序**后的端点 |
| 「每页首末词与页眉吻合」这项检查 | 只查 `pages/` 的文件名，**与 apkg 文件名无关** |

两者在本批刚好重合不代表规则相同；字母序与版面序在跨词形（`labo(u)r`、`math(s)`）时会产生分歧。

### 牌组名

```
及时雨::<lo>-<hi>
```

不带字母，与该页段合并后的事实一致；`<lo>-<hi>` 与文件名同样两端补足三位（如 `001-010`、`091-100`）。

Anki 内部用 `\x1f` 存层级，代码里写 `::`，导出后读回是 `\x1f` —— 校验脚本按 `\x1f` 比对。

---

## 三、笔记类型与模板

| 项 | 值 |
|---|---|
| 笔记类型名 | `Gaokao Vocabulary` |
| 字段 | `Chinese` / `English` / `Type` / `Page` / `WordID` |
| 正面模板 | `{{Chinese}}` |
| 背面模板 | `{{FrontSide}}\n\n<hr id=answer>\n\n{{English}}` |

字段值只填 `Chinese` 与 `English`，其余三个是元数据：

- `Type`：`word` / `phrase` / `sentence`
- `Page`：该词条页码
- `WordID`：该词条（或派生词）的 UUID；合并后的词组卡为多个宿主词条 UUID，以英文逗号 `,` 分隔
- **固定 note type 结构**：`build_apkg.py` 每次都以固定 id `1797056351709`、固定字段/模板 config、`sortf=1`（English 为排序字段）写入 `Gaokao Vocabulary`。直接复用用户已有 note type，反复导入不会生成 `Gaokao Vocabulary+` 副本。
- **GUID**：`tools/note_guids.json` 按卡片五个字段保存 GUID；构建时优先复用，保证导入已有牌组时原地更新笔记并保留复习记录。

---
## 四、三类卡片

### `word` · 单词卡

**中文面**（看中文回忆英文）：

```
v. 保持；保存；抚养，饲养
```

- **只放本词形自己的义项**，一行一个词性，行首必须是 `词性. `
- 同一行不得出现两个词性
- **不堆叠搭配与派生词** —— 每个词组、每个派生词各自独立成卡，否则单词卡会长到几十行
- 不允许出现英文：无音标、无 `（略作 min.）` 这类缩写说明

**英文面**：

```
keep
```

**只有词形，不带音标**，不加短语、例句、派生词。音标只存在语料 JSON 里。

> 同形异读（`last¹` / `last²`）会产生**两张英文面相同、中文面不同**的单词卡，这是预期行为，`sense` 不上卡，靠 `WordID` 区分。

### `phrase` · 词组卡

| 面 | 内容 |
|---|---|
| 中文面 | 词组释义 —— **不加 `phr.` 前缀** |
| 英文面 | 词组本体 |

```
中文面：	（尤指不公正地）把……称为……
英文面：	label ... (as) ...
```

### 词组卡的同义合并与首字母提示

- **合并**：中文释义（去掉省略号、空格并按标点切分后）完全相同的同义词组，只保留一张卡。
  - `English`：各词组用 ` / ` 顺序连接，例如 `with reference to / with regard to / with respect to`
  - `Chinese`：取共同释义，例如 `关于……`
  - `WordID`：写入所有宿主词条的 UUID（逗号分隔）；同一宿主下的词组合并时仍为单个 UUID
  - 源数据 `words/*.json` 中该词组带 `word_ids` 数组；被合并掉的词组的例句移到宿主词条顶层 `example`，成为独立例句卡
- **首字母提示**：中文释义存在共同义项、但不宜合并的词组卡各自保留，在中文末尾加 ` (x)`，`x` 为对应 `WordID` 宿主词条 `word` 的首字母（小写）。
  - 例：`忙于…… (b)`（busy）、`忙于；从事；专心于 (o)`（occupy）、`从事，参与；忙于…… (e)`（engage）、`正忙于…… (m)`（middle）
  - 合并后的词组卡不加提示；提示位于中文面末尾，`check_apkg.py` 校验提示字母与宿主词条一致

**短语卡的中文面只放释义，不带例句**。该短语的例句另出一张独立的 `sentence` 卡；一条短语有几个例句就是几张 `sentence` 卡，不复用短语卡。

**括号的取舍标准**（只看一条：是否泄露答案）：

| 类型 | 例子 | 处理 |
|---|---|---|
| 语法结构提示 | `（to 为介词）`、`（= not ... any longer）`、`（前半句用一般现在时表将来）` | **删** —— 等于把答案结构告诉学习者 |
| 主体/视角限定 | `（老师）上……课`、`（学生）上……课`、`（使……）远离` | **留** —— 没有它两个词条无法区分 |
| 对象/语境限定 | `（尤指不公正地）把……称为……`、`（对……）列提纲`、`（在词典、参考书等中）查阅……` | **留** —— 缺少会改变词义 |
| 语域/搭配限制 | `（常用于否定句）`、`（置于名词后）`、`（常用复数）` | **留** —— 属于用法信息 |
| 同义/等价写法 | `（= the media）`、`（= cellphone）` | **删** —— 等于给出另一个正确答案 |

### `sentence` · 例句卡

| 面 | 内容 |
|---|---|
| 中文面 | 例句译文 + `（对应单词）` |
| 英文面 | 例句英文 |

例句英文面必须是纯英文；「倒装句」这类说明放中文面末尾的括号里。中文面最后固定追加 `（word）` 提示词：短语例句用宿主主词条的 `word`，派生词例句用派生词自身的 `word`。由 `build_apkg.py` 的 `sentence_chinese()` 生成，`check_apkg.py` 逐条校验。

---

## 五、派生词

派生词**独立成一张 `word` 卡**，用**派生词自己的 UUID**，不挂在主词条上。

- `WordID` = 派生词自身的 `id`（不是宿主 id）
- `Page` = 宿主词条的 `page`
- 中文面 = 派生词词性 + 释义
- 英文面 = 派生词形（不带音标）
- 多个词性按词性拆成多行

---
## 六、构建流程（含自代理审阅）

```bash
# 第一步：只生成审阅文本，不打包
BUILD_REVIEW_ONLY=1 .venv/bin/python tools/build_apkg.py

# 第二步：自代理逐份审阅 .review/*.txt，通过后才继续

# 第三步：正式打包
.venv/bin/python tools/build_apkg.py

# 第四步：结构校验
.venv/bin/python tools/check_apkg.py
```

> 构建脚本不再接受按页段单独生成的参数；`BUILD_REVIEW_ONLY=1` 仍会按页段写出 `.review/<lo>-<hi>.txt`。
> 正式打包只生成 `apkg/001-366 a an-zoo.apkg`，不会改写旧版 37 个分包。

### 审阅文本格式

每个页段一个 `.review/<lo>-<hi>.txt`（**不带字母**），逐张卡片用分隔线排开：

```
============================================================
[word] page=221  nuclear#1  /ˈnjuːklɪə(r)/     ← 单词卡：word#sense + 音标
---- 中文面 ----
adj. 核的；核能的
nuclear energy/power 核能
---- 英文面 ----
nuclear /ˈnjuːklɪə(r)/
nuclear energy/power
----------------------------------------
[phrase] page=221  nuclear energy/power          ← 短语卡：写 value，不带音标
---- 中文面 ----
核能
---- 英文面 ----
nuclear energy/power
----------------------------------------
[sentence] page=221  nuclear#1                  ← 例句卡：写所属主词条 word#sense
---- 中文面 ----
……
---- 英文面 ----
……
```

### 自代理审阅清单

只报「明显问题」，不提风格建议：

1. 中文面出现英文单词（词性前缀除外；短语/派生词本体、专有名词、`~s` 允许）
2. 中文面完全没有中文
3. 单词卡中文面第一行不是「词性. 释义」格式
4. 同一行出现两个词性
5. 英文面出现中文或全角标点（括注除外）
6. 英文面为空，或只有音标没有词形
7. 音标缺失 / 空 / 含中文
8. 词形与释义对不上
9. 例句中文面与英文面对不上

审阅按文件分批派给多个自代理并行，每个负责若干 txt，禁止改文件（`tool_filter: {deny: ["write","edit"]}`）。

---

## 七、校验脚本

`tools/check_apkg.py` 读回 `collection.anki21b`（zstd 解压后是 SQLite），逐卡比对：

```python
raw = zstandard.ZstdDecompressor().decompress(z.read('collection.anki21b'), ...)
con = sqlite3.connect(tmp)
con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
```

| 层 | 内容 |
|---|---|
| 语料 | id 为 UUID4 且唯一、`word#sense` 主键不冲突、`trans` 非空、词性合法、释义含中文、`des` 无英文且无残留 `~`、派生词带 `sense` 与 `id` |
| 页面归档 | 扫 `pages/` 文件名里的 `<page> <sw>-<ew>`，与 `words/*.json` 中该页的首末词条比对（**这两者必须吻合**；此项与 apkg 文件名无关） |
| 双向覆盖 | 汇总包与全书卡片双向比对：缺卡报错，**多卡也报错** |
| 页码与牌组 | 每张卡的 `Page` 在 1–366 内；卡片必须位于 `及时雨::<lo>-<hi>`（按 `page` 决定页段，内部 `\x1f` 分隔）；37 个页段牌组齐全，只允许额外的 `Default` 与父级 `及时雨` |
| WordID | 单卡为单个 UUID4；合并词组卡为逗号分隔的多个 UUID4，不得重复；提示字母必须与宿主词条首字母一致，合并词组卡不得带提示 |
| 词组中文 | 与 `words/*.json` 的 `trans` 完全一致（含合并后的共同释义与首字母提示） |
| 中文面 | 单词卡有词性行、单行单词性、剥掉词性/短语/派生词本体后无英文 |
| 例句卡 | 只要求含中文，允许专名 |

退出码 0 全过，1 有错。

---

## 八、示例产物（某次运行快照，非规范）

> 以下为合并同义词组并添加首字母提示后的一次输出，仅供对照格式，**不构成规则**。实际产出以 `words/` 为准。

| 包 | 卡片数 |
|---|---|
| `001-366 a an-zoo.apkg` | 8420（word 5123 / phrase 2213 / sentence 1084） |

---

## 九、常见坑

1. **导出 API 名**：`col.export_anki_package(out_path=, options=, limit=)`，没有 `export_apkg`。anki 26.x 实测可用的构造：

```python
from anki import import_export_pb2 as pb
opts = pb.ExportAnkiPackageOptions()
opts.with_scheduling = False      # 这三个是普通 proto3 bool
opts.with_media = False
opts.with_deck_configs = True
col.export_anki_package(out_path=out, options=opts, limit=pb.ExportLimit())
# 注意：ExportLimit.whole_collection 是空消息字段，要传 generic_pb2.Empty()，不是 bool
```
2. **旧版包陷阱**：`collection.anki2` 里可能只有一句「Please update to the latest Anki version」，真数据在 `collection.anki21b`，必须解开它。

3. **解压要用流式**：`collection.anki21b` 的 zstd 帧**不写 content size**，`ZstdDecompressor().decompress(raw)` 会抛 `could not determine content size in frame header`。正确写法：

```python
import io, zstandard
with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)) as r:
    sqlite_bytes = r.read()
```
4. **牌组分隔符**：Python 侧写 `::`，导出的 SQLite 里是 `\x1f`，比对时按后者。

5. **牌组名是子集判定**：导出包一定带 `Default` 与全部父级条目（`及时雨`），「牌组名精确等于」必须实现成「目标牌组存在于列表中」，否则 100% 报错。
6. **词性白名单**：`n v vt vi adj adv prep pron conj num int interj art aux`，`interj` 容易漏，构建和校验两处要同步。
7. **跨页重复**：同一词在相邻两页都起头时合并成一条、保留首次页码，否则主键冲突。
8. **`des` 无英文**：`（略作 kg）`、`[U]`、`-ll-` 都算英文残留；`-ll-` 移入 `form`，其余删除或改写。校验用「含任意 ASCII 字母即报错」。
9. **分段起点**：是 1/11/21，不是 0/10/20 —— 181-190 而非 180-189。

10. **`SKIP_SPANS` 要显式维护**：当前为 `[]`（171–180 已收齐）。**某页段收全后必须移除对应跳过项**，否则会被永久跳过。
