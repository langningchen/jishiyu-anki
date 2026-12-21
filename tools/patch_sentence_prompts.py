#!/usr/bin/env python3
"""给已有 Anki 集合或 apkg 的 sentence 卡片中文面末尾补上（对应单词）提示词。

用法（建议先关闭 Anki）：
    .venv/bin/python tools/patch_sentence_prompts.py "C:/.../collection.anki2"          # 只预览
    .venv/bin/python tools/patch_sentence_prompts.py "C:/.../collection.anki2" --apply  # 备份后直接改集合，进度不变
    .venv/bin/python tools/patch_sentence_prompts.py "E:/Data/Temp/某某.apkg" -o out.apkg --apply

集合模式：用 Anki 官方 Python 库按 note 更新，保留 note id / guid / card id / 学习进度，同时刷新排序字段。
apkg 模式：解开包内数据库，同样的 note 级更新后重新打包；默认输出 <原名>.patched.apkg，不覆盖原包。
幂等：已经以（word）结尾的句子会跳过；重复运行不会叠加。
"""
import argparse
import io
import json
import os
import re
import shutil
import tempfile
import time
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORDS_DIR = os.path.join(BASE, 'words')


def load_word_map():
    by_id_en, by_id_cn, by_en = {}, {}, {}
    for fn in sorted(os.listdir(WORDS_DIR)):
        if not fn.endswith('.json'):
            continue
        for entry in json.load(open(os.path.join(WORDS_DIR, fn), encoding='utf-8')):
            host_id = entry['id']
            for ext in entry.get('ext', []):
                word = ext['word'] if ext.get('type') == 'word' else entry['word']
                for ex in ext.get('example', []) or []:
                    by_id_en[(host_id, ex['value'])] = word
                    by_id_cn[(host_id, ex['trans'])] = word
                    by_en.setdefault(ex['value'], set()).add(word)
    return by_id_en, by_id_cn, by_en


def lookup_word(by_id_en, by_id_cn, by_en, uid, english, chinese):
    w = by_id_en.get((uid, english))
    if w:
        return w
    w = by_id_cn.get((uid, chinese))
    if w:
        return w
    cands = by_en.get(english)
    if cands and len(cands) == 1:
        return next(iter(cands))
    return None


def patch_db(db_path, apply, maps):
    """用 Anki Collection API 更新 sentence note 的 Chinese 字段。"""
    from anki.collection import Collection
    by_id_en, by_id_cn, by_en = maps
    col = Collection(db_path)
    stats = {'sentence': 0, 'updated': 0, 'already': 0, 'unmatched': [], 'samples': []}
    try:
        notes = []
        for nid in list(col.db.list('select id from notes')):
            note = col.get_note(nid)
            nt = note.note_type()
            names = [f['name'] for f in nt.get('flds', [])]
            need = ('Chinese', 'English', 'Type', 'Page', 'WordID')
            if not all(x in names for x in need):
                continue
            ci = names.index('Chinese'); ei = names.index('English')
            ti = names.index('Type'); pi = names.index('Page'); wi = names.index('WordID')
            if note.fields[ti] != 'sentence':
                continue
            stats['sentence'] += 1
            ch = note.fields[ci]; en = note.fields[ei]
            uid = note.fields[wi]
            word = lookup_word(by_id_en, by_id_cn, by_en, uid, en, ch)
            if not word:
                m = re.search(r'（([^（）]+)）$', ch)
                if m:
                    w2 = lookup_word(by_id_en, by_id_cn, by_en, uid, en, ch[:m.start()])
                    if w2 and m.group(1) == w2:
                        stats['already'] += 1
                        continue
                    word = w2
            if not word:
                stats['unmatched'].append((nid, en[:60], ch[:60], uid))
                continue
            suffix = '（%s）' % word
            if ch.endswith(suffix):
                stats['already'] += 1
                continue
            new_ch = ch + suffix
            stats['updated'] += 1
            if len(stats['samples']) < 5:
                stats['samples'].append((ch, new_ch))
            note.fields[ci] = new_ch
            notes.append(note)
        if apply:
            for note in notes:
                col.update_note(note)
    finally:
        col.close()
    return stats


def patch_apkg(src, out, apply, maps):
    import zstandard
    z = zipfile.ZipFile(src)
    names = z.namelist()
    compressed = False
    if 'collection.anki21b' in names:
        target = 'collection.anki21b'
        raw = z.read(target)
        if raw[:4] == b'\x28\xb5\x2f\xfd':
            with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)) as r:
                db = r.read()
            compressed = True
        else:
            db = raw
    elif 'collection.anki21' in names:
        target = 'collection.anki21'; db = z.read(target)
    else:
        target = 'collection.anki2'; db = z.read(target)
    tmpdir = tempfile.mkdtemp(prefix='anki_patch_')
    try:
        tmpdb = os.path.join(tmpdir, 'collection.anki2')
        open(tmpdb, 'wb').write(db)
        stats = patch_db(tmpdb, apply, maps)
        if apply:
            newdb = open(tmpdb, 'rb').read()
            newentry = zstandard.ZstdCompressor().compress(newdb) if compressed else newdb
            with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zo:
                for n in names:
                    data = newentry if n == target else z.read(n)
                    zo.writestr(n, data)
        return stats
    finally:
        z.close()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path', help='collection.anki2 或 .apkg 文件路径')
    ap.add_argument('--apply', action='store_true', help='真正写入；不加只预览')
    ap.add_argument('-o', '--output', default=None, help='apkg 输出路径；默认 <原名>.patched.apkg')
    args = ap.parse_args()
    maps = load_word_map()
    p = os.path.abspath(args.path)
    if p.lower().endswith('.apkg'):
        out = args.output or (os.path.splitext(p)[0] + '.patched.apkg')
        stats = patch_apkg(p, out, args.apply, maps)
        print('APKG:', p)
        if args.apply: print('OUT :', out)
    else:
        if args.apply:
            bak = p + '.bak-' + time.strftime('%Y%m%d-%H%M%S')
            shutil.copy2(p, bak)
            print('BACKUP:', bak)
        stats = patch_db(p, args.apply, maps)
        print('COLLECTION:', p)
    print('sentence notes:', stats['sentence'])
    print('updated/planned:', stats['updated'])
    print('already ok     :', stats['already'])
    print('unmatched      :', len(stats['unmatched']))
    for x in stats['unmatched'][:20]:
        print('  UNMATCHED', x)
    for old, new in stats['samples']:
        print('  SAMPLE:', old, '=>', new)
    if not args.apply:
        print('预览模式：未写入。加 --apply 执行。')


if __name__ == '__main__':
    main()
