#!/usr/bin/env python3
"""把 words/*.json 词库转成 Anki apkg 数据包。

用法：
    .venv/bin/python tools/build_apkg.py                # 生成包含全部页段牌组的单个汇总 apkg
    BUILD_REVIEW_ONLY=1 .venv/bin/python tools/build_apkg.py   # 只写审阅文本

汇总包内按每 10 页一个牌组，命名 及时雨::<lo>-<hi>（页段两端补足三位）。
旧版按页段拆分的 apkg 已冻结保留，本脚本不会再改写它们。
"""
import json
import os
import re
import shutil
import sqlite3
import sys
import hashlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORDS_DIR = os.path.join(BASE, 'words')
OUT_DIR = os.path.join(BASE, 'apkg')
TMP_DIR = os.path.join(BASE, '.tmp_anki')
REVIEW_DIR = os.path.join(BASE, '.review')
GUID_MAP_PATH = os.path.join(BASE, 'tools', 'note_guids.json')
# 尚未收全的页段，不整理不打包（当前无；171-180 已收全）
SKIP_SPANS = []
BOOK_END = 366
DECK_ROOT = '及时雨'
SPAN = 10

POS_MAP = {
    'n': 'n.', 'v': 'v.', 'vt': 'vt.', 'vi': 'vi.', 'adj': 'adj.', 'adv': 'adv.',
    'prep': 'prep.', 'pron': 'pron.', 'conj': 'conj.', 'num': 'num.',
    'int': 'int.', 'interj': 'interj.', 'art': 'art.', 'aux': 'aux.',
}
FIELDS = ['Chinese', 'English', 'Type', 'Page', 'WordID']
QFORMAT = '{{Chinese}}'
AFORMAT = '{{FrontSide}}\n\n<hr id=answer>\n\n{{English}}'
CSS = ('.card {\n    font-family: arial;\n    font-size: 20px;\n'
       '    line-height: 1.5;\n    text-align: center;\n'
       '    color: black;\n    background-color: white;\n}\n')

# 与现有牌组完全一致的固定 note type 结构（id / 字段 id / 模板 id / sortf=1）。
# 每次打包都写这套固定值，Anki 导入时才会复用已有 Gaokao Vocabulary，不生成 + 后缀副本。
PIN_NT_ID = 1797056351709
PIN_NT_MTIME = 1797311442
PIN_NT_CONFIG = bytes.fromhex(
    '10011a94012e63617264207b0a20202020666f6e742d66616d696c793a20617269616c3b0a'
    '20202020666f6e742d73697a653a20323070783b0a202020206c696e652d6865696768743a'
    '20312e353b0a20202020746578742d616c69676e3a2063656e7465723b0a20202020636f'
    '6c6f723a20626c61636b3b0a202020206261636b67726f756e642d636f6c6f723a2077'
    '686974653b0a7d0a2ab2015c646f63756d656e74636c6173735b313270745d7b617274'
    '69636c657d0a5c7370656369616c7b706170657273697a653d33696e2c35696e7d0a5c'
    '7573657061636b6167655b757466385d7b696e707574656e637d0a5c7573657061636b'
    '6167657b616d7373796d622c616d736d6174687d0a5c706167657374796c657b656d70'
    '74797d0a5c7365746c656e6774687b5c706172696e64656e747d7b30696e7d0a5c6265'
    '67696e7b646f63756d656e747d0a320e5c656e647b646f63756d656e747d42051001'
    '1a01004801')
PIN_FIELDS = [
    (0, 'Chinese', '1a05417269616c201448aece97c4b1a1a2909e01'),
    (1, 'English', '1a05417269616c2014489289f0ecb4aca39db001'),
    (2, 'Type', '1a05417269616c201448d68db1c58bcce4b1cd01'),
    (3, 'Page', '1a05417269616c201448f0f78fa6c7cdfa986e'),
    (4, 'WordID', '1a05417269616c201448dca4f6faf280b49260'),
]
PIN_TMPL_CONFIG = bytes.fromhex(
    '0a0b7b7b4368696e6573657d7d122a7b7b46726f6e74536964657d7d0a0a3c6872206964'
    '3d616e737765723e0a0a7b7b456e676c6973687d7d1a0b7b7b4368696e6573657d7d40'
    'ed8ef8d5b1ab95db9d01')


def clean_gloss(text):
    """只去掉纯英文括注与语域标记，其余保持原文。"""
    text = re.sub(r'（[^（）]*[A-Za-z][^（）]*）', '', text)
    text = re.sub(r'^\[[A-Za-z]\]\s*', '', text)
    return text.strip()


def chinese_lines(entry):
    """单词卡中文面：只放本词形自己的义项，一行一个词性。
    搭配与派生词各自独立成卡，不在此处堆叠。"""
    return ['%s %s' % (POS_MAP[t['type']], clean_gloss(t['des'])) for t in entry['trans']]


def english_lines(entry):
    """单词卡英文面：只有词形，不含音标。"""
    return [entry['word']]


def ext_word(entry, ext):
    """例句对应的词：短语例句挂主词条，派生词例句挂派生词自身。"""
    if ext.get('type') == 'word':
        return ext['word']
    return entry['word']


def sentence_chinese(example, word):
    """句子卡中文面：译文末尾附（对应单词）提示。"""
    return '%s（%s）' % (example['trans'], word)


def phrase_wordid(entry, ext):
    """词组卡的 WordID：合并后的词组以逗号连接多个词条 UUID，未合并时仍为主词条 UUID。"""
    ids = ext.get('word_ids')
    if ids:
        return ','.join(ids)
    return entry['id']


def note_key(chinese, english, ctype, page, uid):
    return '\x1f'.join([chinese, english, ctype, str(page), str(uid)])


def load_guid_map():
    if not os.path.exists(GUID_MAP_PATH):
        return {}
    with open(GUID_MAP_PATH, encoding='utf-8') as f:
        return json.load(f)


def guid_for(guids, key):
    """优先使用既有笔记的 GUID（导入时原地更新、保留复习记录），缺失时给出稳定的兜底 GUID。"""
    if key in guids:
        return guids[key], False
    return 'g' + hashlib.sha1(key.encode('utf-8')).hexdigest()[:10], True


def render_txt(letter, data, lo, hi):
    """把该页段的所有卡片渲染成纯文本，供自代理人工审阅。letter 仅为兼容旧签名。"""
    out = []
    in_span = sorted([e for e in data if lo <= e['page'] <= hi], key=lambda e: (e['page'], e['word']))
    for entry in in_span:
        out.append('=' * 60)
        ph = entry.get('phonetic')
        out.append('[word] page=%d  %s#%d  %s' % (entry['page'], entry['word'], entry['sense'],
                                                  ('/' + ph + '/') if ph else ''))
        out.append('---- 中文面 ----')
        out.extend(chinese_lines(entry))
        out.append('---- 英文面 ----')
        out.extend(english_lines(entry))
        for ex in entry.get('example', []):
            out.append('-' * 40)
            out.append('[sentence] page=%d  %s' % (entry['page'], ex['value']))
            out.append('---- 中文面 ----')
            out.append(sentence_chinese(ex, entry['word']))
            out.append('---- 英文面 ----')
            out.append(ex['value'])
        for e in entry['ext']:
            if e['type'] == 'phrase':
                out.append('-' * 40)
                out.append('[phrase] page=%d  %s' % (entry['page'], e['value']))
                out.append('---- 中文面 ----')
                out.append(e['trans'])
                out.append('---- 英文面 ----')
                out.append(e['value'])
            for ex in e.get('example', []):
                out.append('-' * 40)
                out.append('[sentence] page=%d  %s' % (entry['page'], ex['value']))
                out.append('---- 中文面 ----')
                out.append(sentence_chinese(ex, ext_word(entry, e)))
                out.append('---- 英文面 ----')
                out.append(ex['value'])
            if e['type'] == 'word':
                out.append('-' * 40)
                ph = e.get('phonetic')
                out.append('[word] page=%d  %s#%d  %s' % (entry['page'], e['word'], e.get('sense', 1),
                                                          ('/' + ph + '/') if ph else ''))
                out.append('---- 中文面 ----')
                out.extend('%s %s' % (POS_MAP[t['type']], clean_gloss(t['des'])) for t in e['trans'])
                out.append('---- 英文面 ----')
                out.append(e['word'])
    return '\n'.join(out) + '\n'


def _span_start(page):
    """页码分段的起点：1、11、21……（即 181-190 这一档）。"""
    return ((page - 1) // SPAN) * SPAN + 1


def span_label(lo, hi):
    """页段标签：两端数字不足三位时补前导零（001-010、091-100）。"""
    return '%03d-%03d' % (lo, hi)


def _slug(word):
    """文件名安全词形：去掉括号与斜杠，空格转下划线。"""
    w = word.replace('/', '_').replace('(', '').replace(')', '')
    return re.sub(r'[,.]', '', w).strip() or 'na'


def ensure_notetype(col):
    mm = col.models
    nt = mm.by_name('Gaokao Vocabulary')
    if nt:
        return nt
    nt = mm.new('Gaokao Vocabulary')
    for name in FIELDS:
        mm.add_field(nt, mm.new_field(name))
    tmpl = mm.new_template('Card 1')
    tmpl['qfmt'] = QFORMAT
    tmpl['afmt'] = AFORMAT
    tmpl['bqfmt'] = QFORMAT
    mm.add_template(nt, tmpl)
    nt['css'] = CSS
    # 排序字段固定为 English（ord=1），与用户既有牌组一致，避免同名 note type 被 Anki 重命名成 +
    nt['sortf'] = 1
    mm.add(nt)
    return mm.by_name('Gaokao Vocabulary')


def add_note(col, nt, deck_id, chinese, english, ctype, page, uid, guids=None, stats=None):
    note = col.new_note(nt)
    note['Chinese'] = chinese
    note['English'] = english
    note['Type'] = ctype
    note['Page'] = str(page)
    note['WordID'] = uid
    if guids is not None:
        key = note_key(chinese, english, ctype, page, uid)
        guid, missing = guid_for(guids, key)
        note.guid = guid
        if stats is not None:
            stats['guid_ok' if not missing else 'guid_fallback'] += 1
    col.add_note(note, deck_id)


def build_span(col, letter, data, lo, hi, guids=None, stats=None):
    """letter 为 None 时，把该页段所有字母的词条写进同一个牌组。"""
    nt = ensure_notetype(col)
    if letter is None:
        deck_name = '%s::%s' % (DECK_ROOT, span_label(lo, hi))
    else:
        deck_name = '%s::%s %d-%d' % (DECK_ROOT, letter, lo, hi)
    deck_id = col.decks.id(deck_name)
    total = {'word': 0, 'phrase': 0, 'sentence': 0}
    for entry in data:
        page = entry['page']
        if not (lo <= page <= hi):
            continue
        add_note(col, nt, deck_id, '\n'.join(chinese_lines(entry)),
                 '\n'.join(english_lines(entry)), 'word', page, entry['id'], guids, stats)
        total['word'] += 1
        for ex in entry.get('example', []):
            add_note(col, nt, deck_id, sentence_chinese(ex, entry['word']), ex['value'],
                     'sentence', page, entry['id'], guids, stats)
            total['sentence'] += 1
        for e in entry['ext']:
            if e['type'] == 'phrase':
                add_note(col, nt, deck_id, e['trans'], e['value'],
                         'phrase', page, phrase_wordid(entry, e), guids, stats)
                total['phrase'] += 1
            for ex in e.get('example', []):
                add_note(col, nt, deck_id, sentence_chinese(ex, ext_word(entry, e)), ex['value'],
                         'sentence', page, entry['id'], guids, stats)
                total['sentence'] += 1
        for e in entry['ext']:
            if e['type'] == 'word':
                add_note(col, nt, deck_id,
                         '\n'.join('%s %s' % (POS_MAP[t['type']], clean_gloss(t['des'])) for t in e['trans']),
                         e['word'], 'word', page, e['id'], guids, stats)
                total['word'] += 1
    return deck_name, total


def pin_notetype_db(db_path):
    """把本次临时 collection 的 Gaokao 笔记类型改写为固定 id/字段/模板结构。"""
    con = sqlite3.connect(db_path)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    try:
        row = con.execute("select id from notetypes where name='Gaokao Vocabulary'").fetchone()
        if not row:
            return
        con.execute("delete from notetypes where name='Gaokao Vocabulary'")
        con.execute('delete from fields where ntid=?', (row[0],))
        con.execute('delete from templates where ntid=?', (row[0],))
        con.execute('insert into notetypes (id,name,mtime_secs,usn,config) values (?,?,?,?,?)',
                    (PIN_NT_ID, 'Gaokao Vocabulary', PIN_NT_MTIME, 0, PIN_NT_CONFIG))
        for ord_, name, hexcfg in PIN_FIELDS:
            con.execute('insert into fields (ntid,ord,name,config) values (?,?,?,?)',
                        (PIN_NT_ID, ord_, name, bytes.fromhex(hexcfg)))
        con.execute('insert into templates (ntid,ord,name,mtime_secs,usn,config) values (?,?,?,?,?,?)',
                    (PIN_NT_ID, 0, 'Card 1', 0, 0, PIN_TMPL_CONFIG))
        con.execute('update notes set mid=?', (PIN_NT_ID,))
        con.commit()
    finally:
        con.close()


def load_all():
    """读出 words/ 下所有字母的数据，按字母顺序合并。"""
    out = []
    for f in sorted(os.listdir(WORDS_DIR)):
        if not f.endswith('.json'):
            continue
        out.extend(json.load(open(os.path.join(WORDS_DIR, f), encoding='utf-8')))
    return out


def archived_pages():
    """pages/ 归档文件名里出现的印刷页码集合（无新主词条的续页也算已拍）。"""
    out = set()
    pdir = os.path.join(BASE, 'pages')
    if not os.path.isdir(pdir):
        return out
    for f in os.listdir(pdir):
        m = re.match(r'^[A-Z]-(\d+) ', f)
        if m:
            out.add(int(m.group(1)))
    return out


def main(argv):
    from anki.collection import Collection
    from anki import import_export_pb2 as pb

    args = argv[1:]
    if args:
        print('不再支持按页段单独生成；旧版分包已冻结，直接运行即可生成包含全部页段的汇总包。')
        return 2

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(REVIEW_DIR, exist_ok=True)

    data = load_all()
    if not data:
        print('words/ 下没有数据')
        return
    pages = sorted({e['page'] for e in data} | archived_pages())
    spans = []
    for p in range(_span_start(pages[0]), pages[-1] + 1, SPAN):
        if any(p <= x <= p + SPAN - 1 for x in pages):
            end = p + SPAN - 1
            if p <= BOOK_END <= end:
                end = BOOK_END
            spans.append((p, end))

    build_spans = []
    for a, b in spans:
        in_span = sorted([e for e in data if a <= e['page'] <= b],
                         key=lambda e: (e['page'], e['word']))
        if not in_span:
            print('%d-%d: 无数据，跳过' % (a, b))
            continue
        # 手工跳过列表
        if SKIP_SPANS and any(x <= a and b <= y for x, y in SKIP_SPANS):
            print('%d-%d: 在跳过列表内' % (a, b))
            continue
        # 未拍完的页段不整理：区间内缺任何一页 = 还在拍，不打包
        missing = [x for x in range(a, b + 1) if x not in pages]
        if missing:
            print('%d-%d: 缺页 %s，未拍完，跳过'
                  % (a, b, ','.join(map(str, missing))))
            continue

        txt = render_txt(None, data, a, b)
        txt_path = os.path.join(REVIEW_DIR, '%d-%d.txt' % (a, b))
        open(txt_path, 'w', encoding='utf-8').write(txt)
        print('review: %s (%d 字符)' % (txt_path, len(txt)))
        build_spans.append((a, b, in_span))

    if os.environ.get('BUILD_REVIEW_ONLY') == '1':
        return 0

    guids = load_guid_map()
    if not guids:
        print('提示：未找到 tools/note_guids.json，将使用稳定的兜底 GUID。')
    stats = {'guid_ok': 0, 'guid_fallback': 0}
    grand = {'word': 0, 'phrase': 0, 'sentence': 0}

    workdir = os.path.join(TMP_DIR, 'combined')
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir)
    db_path = os.path.join(workdir, 'collection.anki2')
    col = Collection(db_path)
    try:
        for a, b, in_span in build_spans:
            deck_name, total = build_span(col, None, in_span, a, b, guids, stats)
            for k in grand:
                grand[k] += total[k]
            print('%s: word=%d phrase=%d sentence=%d' % (
                deck_name, total['word'], total['phrase'], total['sentence']))
    finally:
        col.close()
    pin_notetype_db(db_path)
    col = Collection(db_path)
    try:
        ordered = sorted(data, key=lambda e: (e['page'], e['word']))
        start = _slug(ordered[0]['word'])
        end = _slug(ordered[-1]['word'])
        lo, hi = spans[0][0], spans[-1][1]
        out = os.path.join(OUT_DIR, '%s %s-%s.apkg' % (span_label(lo, hi), start, end))
        opts = pb.ExportAnkiPackageOptions()
        opts.with_scheduling = False
        opts.with_media = False
        opts.with_deck_configs = True
        col.export_anki_package(out_path=out, options=opts, limit=pb.ExportLimit())
        print('汇总包: word=%d phrase=%d sentence=%d -> %s' % (
            grand['word'], grand['phrase'], grand['sentence'], out))
        print('GUID: 复用=%d 兜底=%d' % (stats['guid_ok'], stats['guid_fallback']))
        if stats['guid_fallback']:
            print('警告：有 %d 张卡片未在 tools/note_guids.json 中找到 GUID，使用了兜底值。' % stats['guid_fallback'])
    finally:
        col.close()
    shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv) or 0)
