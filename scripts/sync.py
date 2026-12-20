#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Multi-upstream sync for awesome-nanobananapro-prompts.

Collects GPT Image 2.5 prompts/cases from public GitHub repos listed in
sources.yml, deduplicates by prompt fingerprint + URL, and writes:
  data/cases.json       structured dataset (merged, deduped, attributed)
  SYNCED_CASES.md       full case index
  README.md             only replaces the block between SYNC markers

Usage:
  python3 scripts/sync.py            # clone/fetch upstreams then sync
  python3 scripts/sync.py --no-fetch # use existing .cache/sources
"""
import os, sys, re, json, time, hashlib, argparse, subprocess, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "cases.json")
INDEX = os.path.join(ROOT, "SYNCED_CASES.md")
SOURCES = os.path.join(ROOT, "sources.yml")
CACHE = os.path.join(ROOT, ".cache", "sources")
SEC_START = "<!-- SYNC:START -->"
SEC_END = "<!-- SYNC:END -->"
UA = {"User-Agent": "Mozilla/5.0 (compatible; awesome-sync/1.0)"}


def log(msg):
    print("[sync]", msg, flush=True)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def jdump(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_yaml(path):
    """Minimal YAML list-of-maps parser (no PyYAML dependency)."""
    items, cur = [], None
    for raw in open(path, encoding="utf-8"):
        line = raw.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("- "):
            if cur:
                items.append(cur)
            cur = {}
            line = line[2:]
            if ":" in line:
                k, v = line.split(":", 1)
                cur[k.strip()] = v.strip().strip('"').strip("'")
        elif cur and ":" in line:
            k, v = line.split(":", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if v:
                cur[k] = v
    if cur:
        items.append(cur)
    return items


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def fingerprint(text):
    return hashlib.sha1(norm(text).encode("utf-8")).hexdigest()[:16]


def status_id(url):
    m = re.search(r"/status/(\d+)", str(url or ""))
    return m.group(1) if m else None


def fetch(sources, do_fetch=True):
    os.makedirs(CACHE, exist_ok=True)
    for s in sources:
        if s.get("parser") == "local":
            continue
        d = os.path.join(CACHE, s["repo"].replace("/", "_"))
        if not do_fetch:
            continue
        if os.path.isdir(os.path.join(d, ".git")):
            log("update " + s["repo"])
            subprocess.run(["git", "-C", d, "fetch", "--depth", "1", "origin",
                            s.get("branch", "main")], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run(["git", "-C", d, "reset", "--hard", "FETCH_HEAD"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            log("clone " + s["repo"])
            subprocess.run(["git", "clone", "-q", "--depth", "1",
                            "--branch", s.get("branch", "main"),
                            "https://github.com/" + s["repo"] + ".git", d],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def json_files(d, sub=None):
    base = os.path.join(d, sub) if sub else d
    out = []
    for root, _, files in os.walk(base):
        for fn in files:
            if fn.endswith(".json"):
                out.append(os.path.join(root, fn))
    return out


def item(src, **kw):
    it = {
        "id": kw.pop("id", None) or hashlib.sha1(
            (src["id"] + "|" + str(kw.get("prompt") or kw.get("url") or kw.get("title", ""))).encode()
        ).hexdigest()[:16],
        "source": {"id": src["id"], "repo": src["repo"], "license": src.get("license", ""),
                   "url": "https://github.com/" + src["repo"]},
        "title": kw.pop("title", "") or "",
        "prompt": kw.pop("prompt", "") or "",
        "description": kw.pop("description", "") or "",
        "author": kw.pop("author", "") or "",
        "url": kw.pop("url", "") or "",
        "image": kw.pop("image", "") or "",
        "category": kw.pop("category", "") or "General",
        "mode": src.get("mode", "full"),
        "tags": kw.pop("tags", []) or [],
    }
    it.update({k: v for k, v in kw.items() if v is not None})
    if isinstance(it["tags"], str):
        it["tags"] = [t.strip() for t in it["tags"].split(",") if t.strip()]
    it["_fp"] = fingerprint(it["prompt"] or (it["title"] + " " + it["description"]))
    it["_sid"] = status_id(it["url"])
    return it


# ---------- parsers ----------

def p_atlascloud(src, d):
    out = []
    p = os.path.join(d, "data", "prompts.json")
    data = jload(p, [])
    for c in data if isinstance(data, list) else []:
        prompt = c.get("prompt") or ""
        if not prompt:
            continue
        out.append(item(src, title=c.get("title", ""), prompt=prompt,
                        description=c.get("description", ""),
                        author=c.get("author_name", ""),
                        url=c.get("source_link", ""),
                        image=(c.get("image_url") or (c.get("remote_images") or [None])[0] or ""),
                        category=c.get("category", "General"),
                        tags=c.get("prompt_categories", [])))
    return out


def p_youart(src, d):
    out = []
    data = jload(os.path.join(d, "data", "prompts.json"), [])
    seq = data if isinstance(data, list) else (data.get("prompts") or [])
    for c in seq:
        prompt = c.get("prompt") or c.get("content") or ""
        if not prompt:
            continue
        a = c.get("author") or {}
        out.append(item(src, id=c.get("id"), title=c.get("title", ""), prompt=prompt,
                        description=c.get("description", ""),
                        author=a.get("name", "") if isinstance(a, dict) else str(a),
                        url=c.get("sourceLink") or c.get("source_url") or "",
                        image=c.get("thumbnail") or c.get("image", ""),
                        category=c.get("category", "General")))
    return out


def _localized(value, prefer=("zh-CN", "en", "zh", "ja")):
    """Extract text from a localized dict or plain string."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for k in prefer:
            if value.get(k):
                return str(value[k]).strip()
        for v in value.values():
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""


def _prompt_text(prompt):
    """Flatten wangrunlin's structured prompt (dict with steps) into text."""
    if isinstance(prompt, str):
        return prompt.strip()
    if isinstance(prompt, dict):
        parts = []
        steps = prompt.get("steps")
        if isinstance(steps, list):
            for st in steps:
                if isinstance(st, dict):
                    t = _localized(st)
                    if t:
                        parts.append(t)
                elif isinstance(st, str):
                    parts.append(st.strip())
        for k in ("text", "original", "content"):
            if prompt.get(k):
                parts.append(_localized(prompt[k]))
        return "\n".join(p for p in parts if p).strip()
    return ""


def p_wangrunlin(src, d):
    out = []
    for p in json_files(d, os.path.join("data", "prompts")):
        c = jload(p, {})
        if not isinstance(c, dict):
            continue
        prompt = _prompt_text(c.get("prompt")) or _localized(c.get("content"))
        if not prompt:
            continue
        title = _localized(c.get("title"))
        desc = _localized(c.get("summary") or c.get("description"))
        source = c.get("source") or {}
        author = source.get("author", "") if isinstance(source, dict) else ""
        url = source.get("url", "") if isinstance(source, dict) else ""
        previews = c.get("previews") or []
        image = ""
        if isinstance(previews, list) and previews and isinstance(previews[0], dict):
            image = previews[0].get("url", "")
        out.append(item(src, id=c.get("id"), title=title, prompt=prompt,
                        description=desc, author=author, url=url,
                        image=image, category=c.get("category", "General") or "General",
                        tags=c.get("tags", [])))
    return out


def p_renoise(src, d):
    out = []
    for p in json_files(d, os.path.join("data", "prompts")):
        c = jload(p, {})
        if not isinstance(c, dict):
            continue
        prompt = c.get("content") or c.get("prompt") or ""
        if not prompt:
            continue
        a = c.get("author") or {}
        out.append(item(src, id=c.get("id"), title=c.get("title", ""), prompt=prompt,
                        author=a.get("name", "") if isinstance(a, dict) else str(a),
                        url=c.get("sourceLink") or c.get("source_url") or "",
                        image=c.get("thumbnail") or "",
                        category=c.get("category", "General")))
    return out


def p_magiccreator(src, d):
    out = []
    md = read(os.path.join(d, "README.md"))
    # headings ### Title, then first ```text block; source link from nearby markdown link
    chunks = re.split(r"\n### ", md)
    for ch in chunks[1:]:
        title = ch.split("\n", 1)[0].strip()
        m = re.search(r"```(?:text|markdown)?\n(.*?)```", ch, re.S)
        if not m:
            continue
        prompt = m.group(1).strip()
        if not prompt:
            continue
        links = re.findall(r"https://x\.com/[^)\s]+/status/\d+", ch[:800])
        out.append(item(src, title=title, prompt=prompt,
                        url=links[0] if links else "",
                        category="Curated"))
    return out


def p_banana_readme(src, d):
    out = []
    sections = re.split(r"\n### ", read(os.path.join(d, "README.md")))
    for ch in sections[1:]:
        title = ch.split("\n", 1)[0].strip()
        m = re.search(r"```(?:text|prompt)?\n(.*?)```", ch, re.S)
        if not m or not m.group(1).strip():
            continue
        img = re.search(r"!\[[^\]]*\]\((https?://[^)]+)\)", ch)
        link = re.search(r"\[View Prompt Details\]\((https?://[^)]+)\)", ch)
        out.append(item(src, title=title, prompt=m.group(1).strip(),
                        url=link.group(1) if link else "",
                        image=img.group(1) if img else "",
                        category="Curated"))
    return out


def p_saferman(src, d):
    out = []
    base = os.path.join(d, "examples")
    for root, _, files in os.walk(base):
        for fn in files:
            if fn != "文案.md":
                continue
            p = os.path.join(root, fn)
            txt = read(p)
            m = re.search(r"【提示词】\s*(.*?)(?:【|$)", txt, re.S)
            if not m or not m.group(1).strip():
                continue
            prompt = m.group(1).strip()
            category = os.path.relpath(root, base).split(os.sep)[0]
            out.append(item(src, title=os.path.relpath(root, base).replace(os.sep, " / "),
                            prompt=prompt, category=category or "General"))
    return out


def p_twoslides(src, d):
    out = []
    for p in json_files(d, "prompts"):
        pass  # prompt.md is markdown, handled below
    base = os.path.join(d, "prompts")
    if not os.path.isdir(base):
        return out
    for root, _, files in os.walk(base):
        for fn in files:
            if fn != "prompt.md":
                continue
            p = os.path.join(root, fn)
            txt = read(p)
            fm = {}
            fm_m = re.match(r"^---\n(.*?)\n---", txt, re.S)
            body = txt
            if fm_m:
                for line in fm_m.group(1).split("\n"):
                    if ":" in line:
                        k, v = line.split(":", 1)
                        fm[k.strip()] = v.strip()
                body = txt[fm_m.end():]
            # prompt text is under a "## Prompt" section if present
            pm = re.search(r"##\s*Prompt\s*\n(.*?)(?:\n##\s|\Z)", body, re.S)
            prompt = (pm.group(1).strip() if pm else body.strip())
            if not prompt or len(prompt) < 10:
                continue
            out.append(item(src, id=fm.get("id"), title=fm.get("title", ""),
                            prompt=prompt, author=fm.get("contributor", ""),
                            tags=fm.get("tags", ""), category="PPT/Slides"))
    return out


def p_local_baseline(src, d):
    """Import the repo's own 630-case baseline into the merged dataset."""
    out = []
    p = os.path.join(ROOT, "gpt4o-image-prompts-master", "data", "prompts.json")
    data = jload(p, {})
    for c in data.get("items", []):
        source = c.get("source") or {}
        prompts = c.get("prompts") or []
        prompt = "\n".join(prompts) if isinstance(prompts, list) else str(prompts)
        if not prompt.strip():
            continue
        out.append(item(src, id="local-" + str(c.get("id")),
                        title=c.get("title", ""), prompt=prompt,
                        author=source.get("name", "") if isinstance(source, dict) else "",
                        url=source.get("url", "") if isinstance(source, dict) else "",
                        image=(c.get("images") or [None])[0] or "",
                        category="Baseline"))
    return out


PARSERS = {
    "banana_readme": p_banana_readme, "saferman": p_saferman,
    "twoslides": p_twoslides, "local": p_local_baseline,
}


def dedup(cases):
    """Exact fingerprint + near-duplicate by prompt shingle similarity."""
    keep, seen_fp, seen_sid = [], {}, {}
    for c in cases:
        fp, sid = c.get("_fp"), c.get("_sid")
        if fp and fp in seen_fp:
            continue
        if sid and sid in seen_sid:
            continue
        keep.append(c)
        if fp:
            seen_fp[fp] = c
        if sid:
            seen_sid[sid] = c
    # near-duplicate by normalized prompt (first 160 chars) when no status id
    sig = {}
    out = []
    for c in keep:
        key = norm(c.get("prompt"))[:160]
        if key and len(key) > 40:
            if key in sig:
                continue
            sig[key] = c
        out.append(c)
    return out


def write_index(db):
    lines = ["# Nano Banana Pro 同步案例索引", "",
             "> 共 **%d** 条案例，最后同步：**%s**。" % (db["count"], db["updated_at"]),
             "", "## 案例目录", ""]
    by_cat = {}
    for c in db["cases"]:
        by_cat.setdefault(c.get("category") or "General", []).append(c)
    for cat in sorted(by_cat):
        lines.append("### %s（%d）" % (cat, len(by_cat[cat])))
        lines.append("")
        for c in by_cat[cat]:
            title = c.get("title") or c["id"]
            url = c.get("url") or c["source"]["url"]
            bits = ["- [%s](%s)" % (title, url)]
            if c.get("author"):
                bits.append(" — %s" % c["author"])
            bits.append(" · 来源 `%s`" % c["source"]["id"])
            lines.append("".join(bits))
        lines.append("")
    lines += ["## 来源统计", "", "| 来源 | 许可 | 完整提示词 |", "|---|---|---:|"]
    for sid, cnt in sorted(db.get("source_counts", {}).items()):
        lines.append("| [%s](https://github.com/%s) | %s | %d |" %
                     (sid, cnt.get("repo", ""), cnt.get("license", ""), cnt.get("full", 0)))
    lines.append("")
    with open(INDEX, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _md_escape(s):
    return str(s).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _case_image(c):
    for k in ("image", "thumbnail", "poster_url", "img", "image_url"):
        v = c.get(k)
        if isinstance(v, str) and v.startswith("http"):
            return v
    return None


def _first_val(*vals):
    for v in vals:
        if v:
            return v
    return None


def _case_title(c):
    return _first_val(c.get("title_zh"), c.get("title"), c.get("title_en"), c.get("id"))


def _case_url(c):
    return _first_val(c.get("original_url"), c.get("url"))


def _case_author(c):
    a = c.get("author")
    if isinstance(a, dict):
        return a.get("name")
    return a


def _case_source(c):
    s = c.get("source")
    return s.get("id") if isinstance(s, dict) else s


def update_readme(db):
    """Refresh the auto-managed sync block: embed a browsable, image+prompt
    gallery (cases directly visible on README open) while keeping full-index
    links. Images are remote URLs (no repo bytes); prompts use expandable
    details blocks. Block position in the README is preserved."""
    gallery_link = " 与 [GALLERY.md](GALLERY.md)" if os.path.exists(os.path.join(ROOT, "GALLERY.md")) else ""
    cases = db.get("cases", [])
    # prefer image+prompt cases so the preview is truly visual; fall back to
    # prompt cases if there are too few illustrated ones
    pool = [c for c in cases if _case_image(c) and c.get("prompt")]
    if len(pool) < 12:
        pool = [c for c in cases if c.get("prompt")] or cases
    by_cat = {}
    for c in pool:
        by_cat.setdefault(c.get("category") or "其他案例", []).append(c)

    model = db.get("model")
    if not model:
        try:
            model = REPO_MODEL
        except NameError:
            model = db.get("name") or "多上游 GitHub 仓库"

    PER_CAT = 10
    MAX_TOTAL = 30
    preview = []
    shown = 0
    for cat in sorted(by_cat, key=lambda k: -len(by_cat[k])):
        rows = by_cat[cat]
        block = ["### %s（%d）" % (cat, len(rows)), ""]
        took = 0
        for c in rows:
            if took >= PER_CAT or shown >= MAX_TOTAL:
                break
            title = _md_escape(_case_title(c) or c.get("id"))
            url = _case_url(c)
            au = _case_author(c)
            src = _case_source(c)
            meta = []
            if au:
                meta.append("@%s" % _md_escape(str(au)))
            if src:
                meta.append("来源 `%s`" % src)
            if url and isinstance(url, str) and url.startswith("http"):
                head = "**[ %s ](%s)**" % (title, url)
            else:
                head = "**%s**" % title
            if meta:
                head += " · " + " · ".join(meta)
            block.append(head)
            block.append("")
            img = _case_image(c)
            if img:
                block.append('<img src="%s" width="240" alt="%s" />' % (img, _md_escape(title)))
                block.append("")
            prompt = (c.get("prompt") or "").strip()
            if prompt:
                block.append("<details open><summary>📝 提示词（点击折叠/展开）</summary>")
                block.append("")
                block.append("```text")
                block.append(prompt)
                block.append("```")
                block.append("")
                block.append("</details>")
                block.append("")
            block.append("---")
            block.append("")
            took += 1
            shown += 1
        preview.extend(block)
        if shown >= MAX_TOTAL:
            preview.append("> 以上为图文速览（每类最多 %d 条，共 %d 条）。完整 **%d** 条见 [SYNCED_CASES.md](SYNCED_CASES.md)%s。" % (PER_CAT, shown, len(cases), gallery_link))
            preview.append("")
            break

    lines = [
        SEC_START,
        "## 自动同步案例库（%s）" % model,
        "",
        "> 由 GitHub Actions 每日从多个公开仓库合并、去重、署名后自动生成。图片为原帖/官方外链，提示词点开即可复制。",
        "",
        "**当前合计 %d 条案例**（%s 更新）· 完整索引见 [SYNCED_CASES.md](SYNCED_CASES.md)%s，结构化数据见 `data/cases.json`。" % (db["count"], db["updated_at"], gallery_link),
        "",
        "### 🖼️ 图文案例速览（打开即看）",
        "",
    ] + preview + [
        "同步逻辑见 `scripts/sync.py`，上游清单见 `sources.yml`，可在 Actions 页面手动触发。",
        SEC_END,
    ]
    section = "\n".join(lines)
    path = os.path.join(ROOT, "README.md")
    try:
        md = open(path, encoding="utf-8").read()
    except Exception:  # noqa: BLE001
        md = "# Collection\n"
    if SEC_START in md and SEC_END in md:
        md = md.split(SEC_START)[0] + section + md.split(SEC_END)[1]
    else:
        md = md.rstrip("\n") + "\n\n---\n\n" + section + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)

if __name__ == "__main__":
    main()
