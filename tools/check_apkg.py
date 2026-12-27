#!/usr/bin/env python3
"""词库与 apkg 数据包质量检测。

用法：
    .venv/bin/python tools/check_apkg.py                  # 校验 words/*.json 与 apkg/*.apkg
    .venv/bin/python tools/check_apkg.py L 181 190        # 只校验指定字母与页段

退出码：0 全过，1 存在错误。
"""
import json
import os
import re
import sqlite3
import sys
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORDS_DIR = os.path.join(BASE, 'words')
APKG_DIR = os.path.join(BASE, 'apkg')
SPAN = 10

POS_ALLOWED = {'n', 'v', 'vt', 'vi', 'adj', 'adv', 'prep', 'pron',
               'conj', 'num', 'int', 'interj', 'art', 'aux'}
POS_PREFIX = {'n': 'n.', 'v': 'v.', 'vt': 'vt.', 'vi': 'vi.', 'adj': 'adj.',
              'adv': 'adv.', 'prep': 'prep.', 'pron': 'pron.', 'conj': 'conj.',
              'num': 'num.', 'int': 'int.', 'interj': 'interj.', 'art': 'art.', 'aux': 'aux.'}
CN = re.compile(r'[\u4e00-\u9fa5]')
EN_WORD = re.compile(r'[A-Za-z]{2,}')
FW = re.compile(r'[\u3000-\u303f\uff00-\uffef]')
LATIN_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’-]*")
UUID4 = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
HINT_RE = re.compile(r' \(([a-z])\)$')

errors = []
warnings = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def english_tokens(text):
    """提取中文面中残留的拉丁字母词（用于更严格的词语检测）。"""
    return LATIN_TOKEN.findall(text or '')


def check_phrase_chinese(text, tag):
    for tok in english_tokens(text):
        if not re.fullmatch(r'[A-Z]', tok):
            err('%s: 短语中文面残留英文词 %r' % (tag, tok))


def check_sentence_chinese(text, tag):
    for tok in english_tokens(text):
        # 允许首字母大写的专有名词、全大写缩写与 camelCase（如 iPad）
        if tok[0].islower() and not any(c.isupper() for c in tok[1:]):
            err('%s: 例句译文残留英文词 %r' % (tag, tok))


def check_example(ex, tag):
    if not isinstance(ex, dict) or not ex.get('value') or not ex.get('trans'):
        err('%s: 例句字段不全' % tag)
        return
    v, t = ex['value'], ex['trans']
    if CN.search(v):
        err('%s: 例句英文面含中文 %r' % (tag, v[:30]))
    if FW.search(v):
        err('%s: 例句英文面含全角标点 %r' % (tag, v[:30]))
    if not v[:1].isascii():
        err('%s: 例句英文面首字符非 ASCII %r' % (tag, v[:30]))
    if not CN.search(t):
        err('%s: 例句译文无中文 %r' % (tag, t[:30]))
    check_sentence_chinese(t, tag)


# ---------- 数据源校验 ----------
def check_entry(entry, letter, idx):
    tag = '%s[%d] %s#%s' % (letter, idx, entry.get('word'), entry.get('sense'))
    if not UUID4.match(str(entry.get('id', ''))):
        err('%s: id 非法 %r' % (tag, entry.get('id')))
    if not isinstance(entry.get('word'), str) or not entry['word'].strip():
        err('%s: word 缺失' % tag)
    elif CN.search(entry['word']) or FW.search(entry['word']):
        err('%s: word 含中文或全角标点 %r' % (tag, entry['word']))
    if not isinstance(entry.get('page'), int):
        err('%s: page 缺失' % tag)
    if not entry.get('phonetic'):
        err('%s: phonetic 缺失（语料要求保留）' % tag)
    else:
        if '/' in entry['phonetic'] or CN.search(entry['phonetic']) or FW.search(entry['phonetic']):
            err('%s: phonetic 非法（含 /、中文或全角） %r' % (tag, entry['phonetic']))
    trans = entry.get('trans') or []
    if not trans:
        err('%s: trans 为空' % tag)
    for t in trans:
        if t.get('type') not in POS_ALLOWED:
            err('%s: 词性非法 %r' % (tag, t.get('type')))
        if not t.get('des') or not CN.search(t['des']):
            err('%s: 释义无中文 %r' % (tag, t.get('des')))
        if t.get('des') and (re.search(r'[A-Za-z]', t['des']) or '~' in t['des']):
            err('%s: 释义含英文或残留 ~ %r' % (tag, t['des']))
        if t.get('form') and ('（' in t['form'] or '）' in t['form']):
            err('%s: form 含全角括号 %r' % (tag, t['form']))
    for ex in entry.get('example') or []:
        check_example(ex, tag + '.example')
    for e in entry.get('ext') or []:
        if e.get('type') == 'phrase':
            if not e.get('value'):
                err('%s: phrase 缺 value' % tag)
            else:
                face = re.sub(r'（[^（）]*）', '', e['value'])
                if CN.search(face) or FW.search(face):
                    err('%s: phrase 英文面含中文或全角标点 %r' % (tag, e['value']))
            if not e.get('trans') or not CN.search(e['trans']):
                err('%s: phrase 缺中文 %r' % (tag, e.get('value')))
            else:
                trans = e['trans']
                m = HINT_RE.search(trans)
                if m:
                    if e.get('word_ids'):
                        err('%s: 合并词组不应带首字母提示 %r' % (tag, trans))
                    elif m.group(1) != entry['word'][:1].lower():
                        err('%s: 词组首字母提示应为 (%s)，实际 %r' % (
                            tag, entry['word'][:1].lower(), trans))
                    face_trans = trans[:m.start()]
                else:
                    face_trans = trans
                check_phrase_chinese(face_trans, tag)
            wids = e.get('word_ids')
            if wids is not None:
                if not isinstance(wids, list) or len(wids) < 2:
                    err('%s: merged 词组 word_ids 至少需要 2 个 id %r' % (tag, wids))
                else:
                    if len(set(wids)) != len(wids):
                        err('%s: merged 词组 word_ids 重复 %r' % (tag, wids))
                    for wid in wids:
                        if not UUID4.match(str(wid)):
                            err('%s: merged 词组 word_ids 含非法 id %r' % (tag, wid))
                    if entry.get('id') not in wids:
                        err('%s: merged 词组 word_ids 未包含宿主词条 id' % tag)
        elif e.get('type') == 'word':
            if not e.get('word'):
                err('%s: 派生词缺 word' % tag)
            elif CN.search(e['word']) or FW.search(e['word']):
                err('%s: 派生词词形含中文或全角标点 %r' % (tag, e['word']))
            if 'sense' not in e:
                err('%s: 派生词 %r 缺 sense' % (tag, e.get('word')))
            elif not isinstance(e.get('sense'), int):
                err('%s: 派生词 %r sense 非整数' % (tag, e.get('word')))
            if not UUID4.match(str(e.get('id', ''))):
                err('%s: 派生词 %r 缺合法 id' % (tag, e.get('word')))
            for t in e.get('trans') or []:
                if t.get('type') not in POS_ALLOWED:
                    err('%s: 派生词词性非法 %r' % (tag, t.get('type')))
                if not t.get('des') or not CN.search(t['des']):
                    err('%s: 派生词释义无中文 %r' % (tag, t.get('des')))
                if t.get('des') and (re.search(r'[A-Za-z]', t['des']) or '~' in t['des']):
                    err('%s: 派生词释义含英文或残留 ~ %r' % (tag, t['des']))
                if t.get('form') and ('（' in t['form'] or '）' in t['form']):
                    err('%s: 派生词 form 含全角括号 %r' % (tag, t['form']))
        else:
            err('%s: ext 类型非法 %r' % (tag, e.get('type')))
        for ex in e.get('example') or []:
            check_example(ex, tag)


def check_corpus(letter):
    path = os.path.join(WORDS_DIR, '%s.json' % letter)
    if not os.path.exists(path):
        err('%s: 找不到 %s' % (letter, path))
        return []
    data = json.load(open(path, encoding='utf-8'))
    keys = set()
    ids = set()
    for i, entry in enumerate(data):
        check_entry(entry, letter, i)
        key = (entry.get('word'), entry.get('sense'))
        if key in keys:
            err('%s: 主键重复 %s#%s' % (letter, key[0], key[1]))
        keys.add(key)
        if entry.get('id') in ids:
            err('%s: id 重复 %s' % (letter, entry.get('id')))
        ids.add(entry.get('id'))
    return data


# ---------- apkg 校验 ----------
def read_apkg(path):
    if not os.path.exists(path):
        err('找不到 %s' % path)
        return None
    import zstandard
    z = zipfile.ZipFile(path)
    names = set(z.namelist())
    if 'collection.anki21b' not in names:
        err('%s: 缺少 collection.anki21b' % os.path.basename(path))
        return None
    raw = zstandard.ZstdDecompressor().decompress(
        z.read('collection.anki21b'), max_output_size=512 * 1024 * 1024)
    tmp = '/tmp/.check_%d.anki2' % os.getpid()
    open(tmp, 'wb').write(raw)
    con = sqlite3.connect(tmp)
    con.create_collation('unicase', lambda a, b: (a > b) - (a < b))
    rows = [r for r in con.execute(
        'select n.flds, d.name from notes n join cards c on c.nid=n.id join decks d on d.id=c.did')]
    decks = [r[0] for r in con.execute('select name from decks')]
    con.close()
    os.unlink(tmp)
    notes = []
    for f, deck in rows:
        p = f.split('\x1f')
        if len(p) < 5:
            err('%s: 字段数不足 %r' % (path, f[:60]))
            continue
        notes.append({'chinese': p[0], 'english': p[1], 'type': p[2],
                      'page': p[3], 'wordid': p[4], 'deck': deck})
    return notes, decks


def check_chinese_field(note, tag):
    chinese = note['chinese']
    lines = chinese.split('\n')
    if note['type'] == 'sentence':
        # 例句卡：只要求中文译文，允许专名等英文
        if not CN.search(chinese):
            err('%s: 例句卡中文面无中文' % tag)
        return
    if not lines or not lines[0].strip():
        err('%s: 中文面为空' % tag)
        return
    if not CN.search(chinese):
        err('%s: 中文面无中文' % tag)
    if note['type'] == 'word':
        pos_lines = [l for l in lines if re.match(r'^[a-z]+\. ', l)]
        if not pos_lines:
            err('%s: 单词卡没有带词性的释义行' % tag)
        for l in pos_lines:
            if len(re.findall(r'(?:^|；)\s*(?:n|v|vt|vi|adj|adv|prep|pron|conj|num|int|interj|art|aux)\.', l)) > 1:
                err('%s: 一行含多个词性 %r' % (tag, l[:40]))
    pos_re = r'(?:n|v|vt|vi|adj|adv|prep|pron|conj|num|int|interj|art|aux)\.\s*[^；]*'
    for l in lines:
        rest = l
        m = re.match(r'^(phr|der)\.\s*(.*)$', rest)
        if m:
            body = m.group(2)
            body = re.sub(r'^[^\u4e00-\u9fa5（]*', '', body) if CN.search(body) else ''
        else:
            # 无前缀行：短语行 = 英文短语本体 + 中文释义，先切掉前面的英文片段
            body = re.sub(r'^[^\u4e00-\u9fa5（]*', '', rest) if CN.search(rest) else rest
        rest = re.sub(pos_re, '', body)
        rest = re.sub(r'（[^（）]*）', '', rest)
        rest = re.sub(r'[\s；，。]', '', rest)
        if EN_WORD.search(rest):
            err('%s: 中文面残留英文 %r' % (tag, l[:60]))


def load_all():
    out = []
    for f in sorted(os.listdir(WORDS_DIR)):
        if f.endswith('.json'):
            out.extend(json.load(open(os.path.join(WORDS_DIR, f), encoding='utf-8')))
    return out


def check_english_field(note, tag):
    english = note.get('english') or ''
    if not english.strip():
        err('%s: 英文面为空' % tag)
        return
    face = english
    if note.get('type') == 'phrase':
        face = re.sub(r'（[^（）]*）', '', face)
    if CN.search(face) or FW.search(face):
        err('%s: 英文面含中文或全角标点 %r' % (tag, english[:40]))


def check_archives(data):
    bypage = {}
    for e in data:
        bypage.setdefault(e['page'], []).append(e['word'])
    pdir = os.path.join(BASE, 'pages')
    if not os.path.isdir(pdir):
        err('缺少 pages/ 目录')
        return
    count = 0
    for f in sorted(os.listdir(pdir)):
        m = re.match(r'^[A-Z]-(\d+) (.+)\.(jpg|jpeg|png)$', f)
        if not m:
            continue
        p = int(m.group(1))
        rest = m.group(2)
        words = bypage.get(p, [])
        if not words:
            warn('归档页 %s 在词库中无对应词条' % f)
            continue
        exp = words[0] if words[0] == words[-1] else '%s-%s' % (words[0], words[-1])
        if rest != exp:
            err('归档页 %s 文件名首末词与词库不符，应为 %r' % (f, exp))
        count += 1
    print('归档页校验：%d 页' % count)


def check_global_ids(data):
    seen = {}
    for e in data:
        pairs = [(e.get('id'), e.get('word'))]
        for x in e.get('ext') or []:
            if x.get('type') == 'word':
                pairs.append((x.get('id'), x.get('word')))
        for uid, w in pairs:
            if not uid:
                continue
            if uid in seen:
                err('id 全局重复 %r（%s / %s）' % (uid, seen[uid], w))
            else:
                seen[uid] = w


def archived_pages():
    out = set()
    pdir = os.path.join(BASE, 'pages')
    if not os.path.isdir(pdir):
        return out
    for f in os.listdir(pdir):
        m = re.match(r'^[A-Z]-(\d+) ', f)
        if m:
            out.add(int(m.group(1)))
    return out


def ext_word(entry, ext):
    if ext.get('type') == 'word':
        return ext['word']
    return entry['word']


def sentence_chinese(example, word):
    return '%s（%s）' % (example['trans'], word)


def phrase_wordid(entry, ext):
    ids = ext.get('word_ids')
    if ids:
        return ','.join(ids)
    return entry['id']


def expected_cards(data):
    word, phrase, sentence = {}, {}, {}
    for entry in data:
        word[entry['id']] = entry
        for ex in entry.get('example', []):
            sentence[(entry['id'], ex['value'])] = (ex, entry['word'])
        for e in entry['ext']:
            if e['type'] == 'phrase':
                phrase[(phrase_wordid(entry, e), e['value'], e['trans'])] = (e, entry)
            if e['type'] == 'word':
                word[e['id']] = e
            for ex in e.get('example', []):
                sentence[(entry['id'], ex['value'])] = (ex, ext_word(entry, e))
    return word, phrase, sentence


def _slug(word):
    w = word.replace('/', '_').replace('(', '').replace(')', '')
    return re.sub(r'[,.]', '', w).strip() or 'na'


def span_label(lo, hi):
    """页段标签：两端数字不足三位时补前导零（001-010、091-100）。"""
    return '%03d-%03d' % (lo, hi)


def page_span(page):
    lo = ((page - 1) // SPAN) * SPAN + 1
    hi = lo + SPAN - 1
    if lo <= 366 <= hi:
        hi = 366
    return lo, hi


def combined_apkg_path(data):
    ordered = sorted(data, key=lambda e: (e['page'], e['word']))
    pages = sorted({e['page'] for e in data} | archived_pages())
    spans = []
    for p in range(((pages[0] - 1) // SPAN) * SPAN + 1, pages[-1] + 1, SPAN):
        if any(p <= x <= p + SPAN - 1 for x in pages):
            end = min(p + SPAN - 1, 366) if p <= 366 <= p + SPAN - 1 else p + SPAN - 1
            spans.append((p, end))
    lo, hi = spans[0][0], spans[-1][1]
    return os.path.join(APKG_DIR, '%s %s-%s.apkg' % (
        span_label(lo, hi), _slug(ordered[0]['word']), _slug(ordered[-1]['word'])))


def check_apkg(data):
    path = combined_apkg_path(data)
    res = read_apkg(path)
    if res is None:
        return None
    notes, decks = res
    exp_word, exp_phrase, exp_sentence = expected_cards(data)

    seen_word, seen_phrase, seen_sentence = set(), set(), set()
    by_type = {'word': 0, 'phrase': 0, 'sentence': 0}
    for n in notes:
        t = n['type']
        if t not in by_type:
            err('%s: 非法 type %r' % (os.path.basename(path), t))
            continue
        by_type[t] += 1
        tag = '%s[%s %s]' % (os.path.basename(path), t, n['english'][:30].replace('\n', ' '))
        check_chinese_field(n, tag)
        check_english_field(n, tag)
        ids = n['wordid'].split(',')
        if not all(UUID4.match(x) for x in ids):
            err('%s: WordID 非法 %r' % (tag, n['wordid']))
        elif t != 'phrase' and len(ids) != 1:
            err('%s: 非词组卡只能有单个 WordID %r' % (tag, n['wordid']))
        elif t == 'phrase' and len(set(ids)) != len(ids):
            err('%s: 词组卡 WordID 重复 %r' % (tag, n['wordid']))
        try:
            page = int(n['page'])
        except ValueError:
            err('%s: Page 非数字 %r' % (tag, n['page']))
            continue
        if not (1 <= page <= 366):
            err('%s: Page %d 不在 1-366 区间内' % (tag, page))
            continue
        want_deck = '及时雨\x1f%s' % span_label(*page_span(page))
        if n.get('deck') != want_deck:
            err('%s: 卡片所在牌组应为 %r，实际 %r' % (tag, want_deck, n.get('deck')))
        if t == 'word':
            seen_word.add(n['wordid'])
        elif t == 'phrase':
            key = (n['wordid'], n['english'], n['chinese'])
            seen_phrase.add(key)
            exp = exp_phrase.get(key)
            if exp is not None:
                e, _entry = exp
                if n['chinese'] != e['trans']:
                    err('%s: 词组中文不符，期望 %r，实际 %r' % (tag, e['trans'], n['chinese']))
        else:
            seen_sentence.add((n['wordid'], n['english']))
            exp = exp_sentence.get((n['wordid'], n['english']))
            if exp is not None:
                ex, w = exp
                want = sentence_chinese(ex, w)
                if n['chinese'] != want:
                    err('%s: 句子中文提示不符，期望 %r，实际 %r' % (tag, want, n['chinese']))

    for wid in seen_word - set(exp_word):
        err('%s: 多余的单词卡 %s（.apkg 与 words/ 不同步）' % (os.path.basename(path), wid))
    for wid in set(exp_word) - seen_word:
        err('%s: 缺单词卡 %s (%s)' % (os.path.basename(path), wid, exp_word[wid]['word']))
    for wid, v in list(seen_phrase - set(exp_phrase))[:10]:
        err('%s: 多余/不匹配的词组卡 %r' % (os.path.basename(path), v))
    for wid, v in list(set(exp_phrase) - seen_phrase)[:10]:
        err('%s: 缺词组卡 %r' % (os.path.basename(path), v))
    for wid, v in list(seen_sentence - set(exp_sentence))[:10]:
        err('%s: 多余/不匹配的例句卡 %r' % (os.path.basename(path), v[:40]))
    for wid, v in list(set(exp_sentence) - seen_sentence)[:10]:
        err('%s: 缺例句卡 %r' % (os.path.basename(path), v[:40]))

    pages = sorted({e['page'] for e in data} | archived_pages())
    want_decks = set()
    for p in pages:
        want_decks.add('及时雨\x1f%s' % span_label(*page_span(p)))
    for d in sorted(want_decks - set(decks)):
        err('%s: 缺牌组 %r' % (os.path.basename(path), d))
    for d in sorted(set(decks) - want_decks - {'Default', '及时雨'}):
        err('%s: 多余牌组 %r' % (os.path.basename(path), d))

    return {'notes': len(notes), 'by_type': by_type,
            'expected': {'word': len(exp_word), 'phrase': len(exp_phrase),
                         'sentence': len(exp_sentence)}, 'decks': [d for d in decks if d != 'Default']}


SKIP_SPANS = []


def main(argv):
    args = argv[1:]
    if args:
        print('已改为校验单个汇总 apkg，不再接受位置参数。')
        return 2
    for f in sorted(os.listdir(WORDS_DIR)):
        if f.endswith('.json'):
            check_corpus(os.path.splitext(f)[0])
    data = load_all()
    check_archives(data)
    check_global_ids(data)
    stat = check_apkg(data)
    if stat:
        print('汇总包 → 卡片 %d (word %d / phrase %d / sentence %d)，期望 %s，牌组 %d 个' % (
            stat['notes'], stat['by_type']['word'], stat['by_type']['phrase'],
            stat['by_type']['sentence'], stat['expected'], len(stat['decks'])))
    if errors:
        print('\n错误 %d 条：' % len(errors))
        for e in errors[:60]:
            print('  ERR ', e)
        return 1
    if warnings:
        print('\n警告 %d 条：' % len(warnings))
        for w in warnings[:60]:
            print('  WARN ', w)
    print('\n全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
