#!/usr/bin/env python3
"""
FANTASTICS from EXILE TRIBE 公开日程聚合脚本（本地 + 云端通用）

用法：
1. 首次在本地 Mac 上登录 X 和 Instagram（只需一次，登录态保存在 .auth/browser_profile）：
   python scripts/fetch_schedules.py --login

2. 运行抓取并更新 data/schedules.json 与 data/schedules.js：
   python scripts/fetch_schedules.py
"""

import argparse
import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
CONFIG_PATH = ROOT_DIR / "config" / "targets.json"
AUTH_DIR = ROOT_DIR / ".auth" / "browser_profile"


def load_config() -> Dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def make_event_id(source: str, date_str: str, title: str) -> str:
    raw = f"{source}|{date_str}|{title[:60]}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def detect_members(text: str, members: List[str]) -> List[str]:
    norm = unicodedata.normalize("NFKC", text)
    # 团体巡演/团体作品（如 FANTASTICS LIVE TOUR / New Single / New Album）优先归为全員
    if any(k in norm.upper() for k in ["FANTASTICS LIVE TOUR", "NEW SINGLE", "NEW ALBUM", "FANTASTICS MUSEUM"]):
        return ["全員"]
    found = [m for m in members if m in norm]
    return found if found else ["全員"]


def detect_category(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).upper()
    if any(k in t for k in ["FANTASTIC RADIO", "ファンラジ", "ぼっちマイク", "DESIGN YOUR FANTASTIC FUTURE", "WADAX RADIO"]):
        return "RADIO"
    if any(k in t for k in ["DAYDAY", "Mステ", "ミュージックステーション", "CDTV", "ジョブチューン", "有吉ゼミ", "ファンタスティックPARK"]):
        return "TV"
    if any(k in t for k in ["抽選", "先行受付", "先行抽選", "チケットトレード", "エントリー受付", "当落", "シリアル応募", "観覧募集"]):
        return "LOTTERY"
    # 物贩 / 周边 / PHOTO贩售 / 扭蛋 / POP-UP / ETS 线上贩售优先于 LIVE / EVENT / MAGAZINE（排除“番組グッズプレ”这类抽奖赠品）
    t_no_giveaway = t.replace("グッズプレ", "")
    if any(k in t_no_giveaway for k in [
        "GOODS", "グッズ", "物販", "PHOTO販売", "PHOTO発売", "TRIBE PHOTO", "TRIBEPHOTO",
        "CAPSULE", "カプセル", "受注販売", "事後販売", "EC販売", "グッズ販売", "販売決定", "販売スタート",
        "POPUP", "POP-UP", "ポップアップ", "EXILE TRIBE STATION", "トラステ", "ONLINE STORE",
        "アクスタ", "アクリルスタンド", "フォトカード", "キーホルダー"
    ]):
        return "GOODS"
    if any(k in t for k in ["HAPPY BIRTHDAY", "誕生日", "デビュー日", "FANTARO DAY", "結成記念日"]):
        return "ANNIVERSARY"
    # 明确为线上报道/采访文章（如「記事を読む」「レポート記事」）优先判为 WEB，避免因标题提到「発表会」「展覧会」被误判为线下 EVENT
    if any(k in t for k in ["記事を読む", "記事はこちら", "インタビュー記事", "レポート記事", "レポ公開", "WEB記事"]):
        return "WEB"
    # 先行试映会、制作发表会、发售纪念活动、写真展等优先判为 EVENT（避免因正文提到ドラマ/発売被误判）
    if any(k in t for k in ["試写会", "制作発表", "発表会", "リリースイベント", "発売記念イベント", "写真展", "展覧会", "展示", "ハイタッチ", "お渡し会", "舞台挨拶", "トークショー", "点灯式", "公開収録", "公開録音"]):
        return "EVENT"
    # 杂志/封面/几月号优先判为 MAGAZINE（避免因正文含「発売」被判为唱片 RELEASE）
    if any(k in t for k in ["MAGAZINE", "雑誌", "表紙", "バックカバー", "巻頭", "巻末", "月号", "合併号", "増刊", "写真集", "BOOKS", "GL-9", "B-PASS", "BPASS", "JUNON", "ANAN", "PASH", "サンデー毎日"]):
        return "MAGAZINE"
    if any(k in t for k in ["DVD/BLU-RAY", "BLU-RAY", "LIVE DVD", "NEW SINGLE", "NEW ALBUM"]):
        return "RELEASE"
    if any(k in t for k in ["STATIONHEAD", "リスニングパーティ", "YOUTUBE", "生配信", "インスタライブ", "インライ", "INSTA LIVE", "TIKTOKライブ", "ABEMA", "TVER", "AR WEB", "インタビュー", "記事", "前編", "後編", "ENCORE"]) or re.search(r"(?<![A-Z0-9])(?:CL|WEB)(?![A-Z0-9])", t):
        return "WEB"
    if any(k in t for k in ["ドラマ", "木ドラ", "月9", "火ドラ", "水ドラ", "金ドラ", "土ドラ", "日9", "大河", "連続テレビ小説", "DRAMA"]):
        return "DRAMA"
    if any(k in t for k in ["映画", "劇場版", "ロードショー", "MOVIE", "シネマ"]):
        return "MOVIE"
    if any(k in t for k in ["LIVE", "TOUR", "公演", "CONCERT", "FES", "フェス", "ファンミ", "FANMEETING", "FANTIME", "アリーナ", "ドーム", "対バン"]):
        return "LIVE"
    if any(k in t for k in ["イベント", "EVENT", "ブランド"]):
        return "EVENT"
    if any(k in t for k in ["TV", "テレビ", "放送", "生放送", "特番", "NTV", "TBS", "フジ", "テレ朝", "NHK", "NIPPON TV", "YOMIURI TV"]):
        return "TV"
    if any(k in t for k in ["RADIO", "ラジオ", "FM", "RADIKO"]):
        return "RADIO"
    if any(k in t for k in ["屋外広告", "広告"]):
        return "OTHER"
    if any(k in t for k in ["RELEASE", "SINGLE", "ALBUM", "発売", "リリース", "配信", "MV", "PRE-SAVE", "DVD", "BLU-RAY"]):
        return "RELEASE"
    return "OTHER"


NOISE_KEYWORDS = ["お譲り", "譲ります", "求めています", "チケット譲", "同行者募集", "交換希望", "定価以下"]


def parse_jp_datetime(text: str, fallback_dt: datetime) -> Tuple[Optional[str], str, str, str]:
    """
    从日文推文/帖文中提取 (date_str, end_date_str, start_time, end_time)。
    若未明确提到未来日程日期，则仅在文本像「出演/放送/配信/発売/公開」预告时回退到发帖日期，否则返回 None（过滤纯日常晒照）。
    """
    text = unicodedata.normalize("NFKC", text)
    # 排除杂志刊号（如 2026/12/09号、12/9号、12月9日号、2027年1/17・24合併号），避免被误识别为发售日期
    date_text = re.sub(r"(?:20\d{2}\s*[年/\-\.]\s*)?\d{1,2}\s*[月/\-\.]\s*\d{1,2}(?:\s*[・･/〜~\-]\s*\d{1,2})?\s*日?\s*(?:合併|増刊)?号", " ", text)
    year = fallback_dt.year
    date_str: Optional[str] = None
    end_date_str: str = ""

    # 优先匹配跨日区间，如 12/25(金)10:00〜1/11(月・祝)23:59
    m_date_range = re.search(
        r"(?<!\d)(\d{1,2})\s*[月/]\s*(\d{1,2})\s*日?(?:\s*[\(（][^\)）]+[\)）])?(?:\s*\d{1,2}:\d{2})?\s*[〜~\-−–]\s*(\d{1,2})\s*[月/]\s*(\d{1,2})\s*日?",
        date_text,
    )
    # 匹配 2026年12月25日 或 26/12/15 (两位年份) 或 12月25日 或 12/25 或 12.25(金)
    m_ymd = re.search(r"(20\d{2})\s*[年/\-\.]\s*(\d{1,2})\s*[月/\-\.]\s*(\d{1,2})\s*日?", date_text)
    m_2digit_ymd = re.search(r"(?<!\d)(2[5-9])\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})(?!\d)", date_text)
    m_md = re.search(r"(?<!\d)(\d{1,2})\s*[月/]\s*(\d{1,2})\s*日?", date_text)
    m_dot_md = re.search(r"(?<!\d)(\d{1,2})\.(\d{1,2})\s*[\(（][月火水木金土日]", date_text)
    if m_date_range:
        m1, d1, m2, d2 = int(m_date_range.group(1)), int(m_date_range.group(2)), int(m_date_range.group(3)), int(m_date_range.group(4))
        if 1 <= m1 <= 12 and 1 <= d1 <= 31 and 1 <= m2 <= 12 and 1 <= d2 <= 31:
            y1 = year + 1 if (fallback_dt.month == 12 and m1 == 1) else year
            y2 = y1 + 1 if (m1 == 12 and m2 < m1) else y1
            date_str = f"{y1:04d}-{m1:02d}-{d1:02d}"
            end_date_str = f"{y2:04d}-{m2:02d}-{d2:02d}"
    elif m_ymd:
        y, m, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            date_str = f"{y:04d}-{m:02d}-{d:02d}"
    elif m_2digit_ymd:
        y, m, d = 2000 + int(m_2digit_ymd.group(1)), int(m_2digit_ymd.group(2)), int(m_2digit_ymd.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            date_str = f"{y:04d}-{m:02d}-{d:02d}"
    elif m_md:
        m, d = int(m_md.group(1)), int(m_md.group(2))
        if 1 <= m <= 12 and 1 <= d <= 31:
            # 跨年修正：如 12 月发帖提到 1 月的活动
            target_year = year + 1 if (fallback_dt.month == 12 and m == 1) else year
            date_str = f"{target_year:04d}-{m:02d}-{d:02d}"
    elif m_dot_md:
        m, d = int(m_dot_md.group(1)), int(m_dot_md.group(2))
        if 1 <= m <= 12 and 1 <= d <= 31:
            target_year = year + 1 if (fallback_dt.month == 12 and m == 1) else year
            date_str = f"{target_year:04d}-{m:02d}-{d:02d}"

    # 判断是否包含日程关键词
    schedule_kw = [
        "出演", "生出演", "ゲスト", "放送", "生放送", "配信", "生配信",
        "発売", "リリース", "公開", "解禁", "開催", "公演", "開場", "開演",
        "スタート", "開始", "ON AIR", "O.A", "OA",
        "インタビュー", "記事", "前編", "後編", "ar web", "WEB"
    ]
    web_pub_kw = ["インタビュー", "記事", "前編", "後編", "ar web", "公開中", "記事公開"]
    if not date_str:
        if any(k in text for k in schedule_kw):
            if "明日" in text:
                date_str = (fallback_dt + timedelta(days=1)).strftime("%Y-%m-%d")
            elif "本日" in text or "今夜" in text or "今日" in text:
                date_str = fallback_dt.strftime("%Y-%m-%d")
            elif any(k.lower() in text.lower() for k in web_pub_kw):
                date_str = fallback_dt.strftime("%Y-%m-%d")
        if not date_str:
            return None, "", "", ""

    # 提取时间：20:00〜21:30 / 20:00 / よる8時
    start_time, end_time = "", ""
    m_range = re.search(r"(\d{1,2}:\d{2})\s*[〜~\-−–]\s*(\d{1,2}:\d{2})", text)
    m_single = re.search(r"(?<!\d)(\d{1,2}:\d{2})(?!\d)", text)
    m_jp_time = re.search(r"(午前|午後|よる|あさ|ひる|深夜)?\s*(\d{1,2})\s*時\s*(\d{1,2})?\s*分?", text)

    if m_range:
        h1, min1 = m_range.group(1).split(":")
        h2, min2 = m_range.group(2).split(":")
        start_time = f"{int(h1):02d}:{min1}"
        end_time = f"{int(h2):02d}:{min2}"
    elif m_single:
        h1, min1 = m_single.group(1).split(":")
        hr = int(h1)
        # 检查是否有 PM / p.m. / 午後
        after = text[m_single.end():m_single.end() + 8].lower()
        before = text[max(0, m_single.start() - 6):m_single.start()].lower()
        if ("pm" in after or "p.m." in after or "午後" in before or "よる" in before) and hr < 12:
            hr += 12
        if hr <= 29:
            start_time = f"{hr % 24:02d}:{min1}"
    elif m_jp_time:
        period = m_jp_time.group(1) or ""
        hr = int(m_jp_time.group(2))
        mn = int(m_jp_time.group(3) or 0)
        if period in ("午後", "よる") and hr < 12:
            hr += 12
        if 0 <= hr <= 23 and 0 <= mn <= 59:
            start_time = f"{hr:02d}:{mn:02d}"

    return date_str, end_date_str, start_time, end_time


VENUE_PATTERNS = [
    ("HMV&BOOKS online", ["HMV&BOOKS online", "HMV&BOOKS"]),
    ("EXILE TRIBE STATION", ["EXILE TRIBE STATION", "トラステ"]),
    ("TBS", ["TBS", "(TBS)", "（TBS）"]),
    ("日本テレビ", ["日本テレビ", "日テレ", "NTV", "DayDay."]),
    ("テレビ朝日", ["テレビ朝日", "テレ朝", "Mステ"]),
    ("フジテレビ", ["フジテレビ", "フジ"]),
    ("テレビ東京", ["テレビ東京", "テレ東"]),
    ("NHK", ["NHK"]),
    ("FM大阪", ["FM大阪", "FANTASTIC RADIO"]),
    ("YouTube", ["YouTube"]),
    ("ABEMA", ["ABEMA"]),
    ("Stationhead", ["Stationhead"]),
    ("CL", ["CL"]),
    ("TVer", ["TVer"]),
    ("日本武道館", ["日本武道館"]),
    ("東京ドーム", ["東京ドーム"]),
    ("京セラドーム大阪", ["京セラドーム"]),
]

GENERIC_HASHTAGS = {
    "FANTASTICS", "FANTASTICSfromEXILETRIBE", "EXILE", "EXILETRIBE", "LDH",
    "世界", "佐藤大樹", "澤本夏輝", "瀬口黎弥", "堀夏喜", "木村慧人", "八木勇征", "中島颯太",
    "出演", "ゲスト", "お知らせ", "拡散希望",
}


def detect_venue(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text)
    m_venue = re.search(r"(?:会場|場所)\s*[:：]\s*([^\n]+)", norm)
    if m_venue:
        v = m_venue.group(1).strip()
        if len(v) > 45:
            v = v[:42] + "..."
        return v
    for venue_name, kws in VENUE_PATTERNS:
        for k in kws:
            if k.isascii() and len(k) <= 3:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(k)}(?![A-Za-z0-9])", norm):
                    return venue_name
            elif k.lower() in norm.lower():
                return venue_name
    return ""


def clean_x_noise(text: str, keep_newlines: bool = False) -> str:
    t = unicodedata.normalize("NFKC", text)
    # 去掉 X 界面提示与装饰线
    t = re.sub(r"^(?:[A-Z][a-z]{2}\s+\d{1,2}\s*)?", "", t)
    for noise in ["Translated from Japanese", "Show original", "Show more", "日本語から翻訳", "原文を表示", "さらに表示"]:
        t = t.replace(noise, "")
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[⋱⋰⊹┈━─＝=★☆♪🎵🗓️✨😃☺️🎧✔︎📢📣🎪⚠️]+", " ", t)
    if keep_newlines:
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines()]
        return "\n".join([ln for ln in lines if ln])
    t = re.sub(r"\s+", " ", t).strip()
    return t


def extract_key_details(text: str, title: str) -> str:
    lines = clean_x_noise(text, keep_newlines=True).splitlines()
    picked: List[str] = []
    for ln in lines:
        if ln.startswith("#") or ln == title:
            continue
        if any(k in ln for k in ["時台", "時から", "出演", "ゲスト", "コラボ", "歌唱", "放送", "発売", "配信", "開場", "開演"]):
            clean_ln = re.sub(r"^⏰\s*", "", ln).strip()
            if clean_ln and clean_ln not in picked:
                picked.append(clean_ln)
        if len(picked) >= 3:
            break
    return " / ".join(picked)


def extract_clean_title(text: str, members: List[str]) -> str:
    lines = clean_x_noise(text, keep_newlines=True).splitlines()
    # 过滤掉纯标签行、日期/会场行、\本日開催/ 这类装饰头
    content_lines: List[str] = []
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if re.match(r"^[\\／/]+$", s) or re.match(r"^[\\／/].*[\\／/]$", s):
            continue
        if re.match(r"^(?:日時|時間|会場|場所|出演|詳細)\s*[:：]", s):
            continue
        if all(part.startswith("#") for part in s.split()):
            continue
        content_lines.append(s)

    # 0. 特殊场景优先：广播 【...】 标题 / 屋外广告 / 演唱会DVD
    joined_norm = clean_x_noise(text)
    if detect_category(joined_norm) == "RADIO":
        m_radio_hdr = re.search(r"【([^】]{4,60})】", joined_norm)
        if m_radio_hdr and not any(g in m_radio_hdr.group(1) for g in ["お知らせ", "出演情報", "放送情報", "ラジオ"]):
            return m_radio_hdr.group(1).strip()
    if "屋外広告" in joined_norm and "Spotify" in joined_norm:
        m_ep = re.search(r"(1st\s*EP\s*[『「][^』」]+[』」])", joined_norm)
        return f"Spotify屋外広告 {m_ep.group(1)}" if m_ep else "Spotify屋外広告"
    if "DVD/Blu-ray" in joined_norm and "LIVE TOUR" in joined_norm:
        m_tour = re.search(r'(DVD/Blu-ray[^\n]*?\s+FANTASTICS LIVE TOUR\s+\d{4}\s+["“][^"”]+["”])', joined_norm)
        if m_tour:
            return m_tour.group(1).strip()

    # 1. 如果有包含 『...』 或 「...」 的行，保留完整活动名（如 1st EP「Puzzle」発売記念 スペシャルリリースイベント）
    for idx, ln in enumerate(content_lines):
        if re.search(r"[『「][^』」]{2,45}[』」]", ln):
            title = re.sub(r"#\S+\s*", "", ln).strip()
            # 如果下一行是 "スペシャルリリースイベント" / "先行試写会&制作発表" 这类续行，拼在一起
            if idx + 1 < len(content_lines) and any(k in content_lines[idx + 1] for k in ["イベント", "ライブ", "ツアー", "公演", "試写会", "制作発表", "発表会"]):
                next_ln = re.sub(r"(?:#\S+\s*|開催決定!?)", "", content_lines[idx + 1]).strip()
                if next_ln and len(title) + len(next_ln) <= 65:
                    title = f"{title} {next_ln}"
            if len(title) >= 4:
                return title

    cleaned = " ".join(content_lines) if content_lines else clean_x_noise(text)
    # 2. 其次提取有效话题标签（如 #ジョブチューン -> ジョブチューン）
    tags = re.findall(r"#([^\s#()（）]+)", clean_x_noise(text))
    for tag in tags:
        if tag.upper() not in {g.upper() for g in GENERIC_HASHTAGS} and tag not in members:
            return tag

    # 3. 兜底：去掉标签，取核心短句
    no_tags = re.sub(r"#\S+", "", cleaned).strip()
    if len(no_tags) > 48:
        no_tags = no_tags[:45] + "..."
    return no_tags or cleaned[:45]


def format_unified_title(title: str, venue: str, raw_text: str = "") -> str:
    """统一标题格式为：电视台/电台/主办方/出版社『活动名』 #期号（如有）"""
    t = title.strip()
    if not t:
        return t

    # 如果标题仅被 「...」 包裹且没有 『...』，统一外层为 『...』
    if t.startswith("「") and t.endswith("」") and "『" not in t:
        t = f"『{t[1:-1].strip()}』"

    # 若未包含主办方/电视台/电台前缀且已识别出 venue，则自动补在最前面
    if venue:
        v_short = venue.split("/")[0].strip()
        if v_short and v_short.lower() not in t.lower():
            if "『" in t or "「" in t or t.startswith("【"):
                t = f"{v_short}{t}"
            else:
                t = f"{v_short}『{t}』"

    # 若原文有期号（如 #422、vol.12、第3回），补充在末尾
    norm_raw = unicodedata.normalize("NFKC", raw_text or "")
    m_ep_num = re.search(r"(?<![A-Za-z0-9])(#\d{1,4})\b", norm_raw)
    if m_ep_num and m_ep_num.group(1) not in t:
        t = f"{t} {m_ep_num.group(1)}"

    return t


def summarize_title(text: str, prefix: str = "") -> str:
    clean = clean_x_noise(text)
    if len(clean) > 68:
        clean = clean[:65] + "..."
    return f"{prefix}{clean}" if prefix else clean


def fetch_youtube_rss(channel_id: str, members: List[str]) -> List[Dict[str, Any]]:
    if not channel_id:
        return []
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    events = []
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns)[:15]:
            title = entry.findtext("atom:title", default="", namespaces=ns)
            published = entry.findtext("atom:published", default="", namespaces=ns)
            link_el = entry.find("atom:link", ns)
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            if not published:
                continue
            dt = datetime.fromisoformat(published.replace("Z", "+00:00")).astimezone(JST)
            date_str = dt.strftime("%Y-%m-%d")
            events.append({
                "id": make_event_id("youtube", date_str, title),
                "title": title,
                "date": date_str,
                "end_date": "",
                "start_time": dt.strftime("%H:%M"),
                "end_time": "",
                "timezone": "JST",
                "category": "WEB",
                "source": "youtube",
                "source_handle": "@fantastics_fext",
                "venue": "YouTube Official",
                "members": detect_members(title, members),
                "description": "YouTube 官方频道更新",
                "url": link,
            })
    except Exception as e:
        print(f"[YouTube] 抓取失败: {e}")
    return events


def launch_browser_context(p, headless: bool):
    """优先调用本机 Google Chrome 并隐藏自动化特征，找不到时回退到内置 Chromium。"""
    kwargs = dict(
        user_data_dir=str(AUTH_DIR),
        headless=headless,
        locale="ja-JP",
        extra_http_headers={"Accept-Language": "ja-JP,ja;q=0.9"},
        viewport={"width": 1280, "height": 840},
        ignore_default_args=["--enable-automation"],
        args=["--disable-blink-features=AutomationControlled", "--disable-features=Translate"],
    )
    try:
        return p.chromium.launch_persistent_context(channel="chrome", **kwargs)
    except Exception:
        return p.chromium.launch_persistent_context(**kwargs)


def run_playwright_login():
    from playwright.sync_api import sync_playwright

    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    print("=== 首次登录模式 ===")
    print("浏览器即将打开，请依次登录 X (x.com) 和 Instagram (instagram.com)。")
    print("登录完成后，直接关闭浏览器窗口即可保存会话。")
    with sync_playwright() as p:
        ctx = launch_browser_context(p, headless=False)
        page1 = ctx.pages[0] if ctx.pages else ctx.new_page()
        page1.goto("https://x.com/login")
        page2 = ctx.new_page()
        page2.goto("https://www.instagram.com/accounts/login/")
        try:
            page1.wait_for_event("close", timeout=600_000)
        except Exception:
            pass
        ctx.close()
    print(f"登录态已保存到: {AUTH_DIR}")


def extract_x_tweets_from_page(page, source_handle: str, members: List[str], limit: int = 10, require_fantastics: bool = False) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    try:
        page.wait_for_selector("article, [data-testid='tweet'], [data-testid='tweetText']", timeout=15000)
    except Exception:
        body_snippet = ""
        try:
            full_body = re.sub(r"\s+", " ", page.locator("body").inner_text(timeout=2000))
            body_snippet = full_body[140:460] if len(full_body) > 140 else full_body
        except Exception:
            pass
        print(f"  -> 未检测到推文元素 (当前URL: {page.url} | 主区文本: {body_snippet})")
        return events

    articles = page.locator("article")
    total_found = articles.count()
    count = min(total_found, limit)
    now_jst = datetime.now(JST)

    text_ok = 0
    for i in range(count):
        art = articles.nth(i)
        text = ""
        try:
            # 如果 X 开启了自动翻译，先点一下「Show original / 显示原文 / 原文を表示」还原日文原文
            try:
                orig_btn = art.locator("button:has-text('Show original'), span:has-text('Show original'), button:has-text('显示原文'), span:has-text('显示原文'), button:has-text('查看原文'), span:has-text('查看原文'), button:has-text('原文を表示'), span:has-text('原文を表示')")
                if orig_btn.count() > 0:
                    orig_btn.first.click(timeout=1000)
                    time.sleep(0.8)
            except Exception:
                pass

            text_loc = art.locator("[data-testid='tweetText'], div[lang]")
            if text_loc.count() > 0:
                text = text_loc.first.inner_text(timeout=2000)
            else:
                raw_lines = [ln.strip() for ln in art.inner_text(timeout=2000).splitlines() if ln.strip()]
                # 跳过前几行账号名/handle/日期，取正文
                if len(raw_lines) > 3:
                    text = "\n".join(raw_lines[3:])
            if not text:
                continue
            text_ok += 1
        except Exception as e:
            print(f"  [调试] 第{i+1}条读取正文异常: {e}")
            continue

        text_norm = unicodedata.normalize("NFKC", text)
        if source_handle == "X Tag检索":
            if any(nk in text_norm for nk in NOISE_KEYWORDS):
                continue
            if not is_fantastics_related(text_norm, members):
                continue
        elif require_fantastics and not is_fantastics_related(text_norm, members):
            continue

        tweet_url = ""
        fallback_dt: Optional[datetime] = None
        try:
            time_el = art.locator("time").first
            iso_ts = time_el.get_attribute("datetime", timeout=1500)
            if iso_ts:
                fallback_dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00")).astimezone(JST)
        except Exception:
            pass
        try:
            status_link = art.locator("a[href*='/status/']").first.get_attribute("href", timeout=1000)
            if status_link:
                tweet_url = f"https://x.com{status_link}" if status_link.startswith("/") else status_link
        except Exception:
            pass

        date_str, end_date_str, start_time, end_time = parse_jp_datetime(text_norm, fallback_dt or now_jst)
        if not date_str:
            continue
        # 若推文没有写明具体日期（仅写了「本日/今日」），但也没读到推文的真实发布时间，则跳过以防误判成今天
        if fallback_dt is None and not re.search(r"\d{1,2}\s*[月/\.]\s*\d{1,2}", text_norm):
            continue

        default_url = f"https://x.com/{source_handle.lstrip('@')}" if source_handle.startswith("@") else page.url

        # 支持一条「出演情報」推文内包含多条时间段日程（如 📺9:00~ DayDay / 📺23:59~ ダウト / 📱23:00~ Stationhead）
        time_blocks = re.split(r"(?=(?:📺|📱|📻)\s*\d{1,2}:\d{2})", text_norm)
        if len(time_blocks) >= 2 and "出演情報" in time_blocks[0]:
            header_date, _, _, _ = parse_jp_datetime(time_blocks[0], fallback_dt or now_jst)
            base_date = header_date or date_str
            for blk in time_blocks[1:]:
                _, _, b_start, b_end = parse_jp_datetime(blk, fallback_dt or now_jst)
                b_venue = detect_venue(blk)
                b_title = format_unified_title(extract_clean_title(blk, members), b_venue, blk)
                events.append({
                    "id": make_event_id("x", base_date, f"{b_start}|{b_title}"),
                    "title": b_title,
                    "date": base_date,
                    "end_date": "",
                    "start_time": b_start,
                    "end_time": b_end,
                    "timezone": "JST",
                    "category": detect_category(blk),
                    "source": "x",
                    "source_handle": source_handle,
                    "venue": b_venue,
                    "members": detect_members(blk, members),
                    "details": "",
                    "description": clean_x_noise(blk, keep_newlines=True)[:300],
                    "url": tweet_url or default_url,
                })
            continue

        raw_title = extract_clean_title(text_norm, members)
        ev_venue = detect_venue(text_norm)
        clean_title = format_unified_title(raw_title, ev_venue, text_norm)
        events.append({
            "id": make_event_id("x", date_str, text_norm),
            "title": clean_title,
            "date": date_str,
            "end_date": end_date_str,
            "start_time": start_time,
            "end_time": end_time,
            "timezone": "JST",
            "category": detect_category(text_norm),
            "source": "x",
            "source_handle": source_handle,
            "venue": ev_venue,
            "members": detect_members(text_norm, members),
            "details": extract_key_details(text_norm, clean_title),
            "description": clean_x_noise(text_norm, keep_newlines=True)[:500],
            "url": tweet_url or default_url,
        })
    print(f"  -> 读取 {count}/{total_found} 条推文 (正文成功 {text_ok} 条)，提取出 {len(events)} 条日程")
    return events


def is_fantastics_related(text: str, members: List[str]) -> bool:
    norm = unicodedata.normalize("NFKC", text)
    if "FANTASTICS" in norm.upper():
        return True
    # 避免日语常用词「世界」(如 世界中/世界初) 误匹配到其他艺人新闻
    other_members = [m for m in members if m != "世界"]
    if any(m in norm for m in other_members):
        return True
    if re.search(r"(?:EXILE\s*世界|山本世界|出演\s*[:：]\s*世界|世界\s*[\(（]EXILE)", norm):
        return True
    return False


def expand_regular_shows(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """将常规固定节目（如每周广播）自动展开到 2027 年底。"""
    events: List[Dict[str, Any]] = []
    start_day = datetime.now(JST).date()
    for show in cfg.get("regular_shows", []):
        weekday = int(show.get("weekday", 0))  # 0=Mon, 1=Tue ... 6=Sun
        until_str = show.get("until", "2027-12-31")
        until_day = datetime.strptime(until_str, "%Y-%m-%d").date()
        cur = start_day
        while cur <= until_day:
            if cur.weekday() == weekday:
                d_str = cur.strftime("%Y-%m-%d")
                title = show["title"]
                events.append({
                    "id": make_event_id("regular", d_str, title),
                    "title": title,
                    "date": d_str,
                    "end_date": "",
                    "start_time": show.get("start_time", ""),
                    "end_time": show.get("end_time", ""),
                    "timezone": "JST",
                    "category": show.get("category", "RADIO"),
                    "source": "official",
                    "source_handle": "Regular 常规节目",
                    "venue": show.get("venue", ""),
                    "members": show.get("members", ["全員"]),
                    "details": "常规固定节目（已自动更新至 2027 年）",
                    "description": f"{title} 常规播出",
                    "url": show.get("url", ""),
                })
            cur += timedelta(days=1)
    return events


def parse_media_summary_page(body_text: str, detail_url: str, members: List[str], fallback_dt: datetime) -> List[Dict[str, Any]]:
    """解析类似『2026年12月メディア出演・掲載情報』这种整月汇总新闻页，拆分成独立日程。"""
    events: List[Dict[str, Any]] = []
    section_cat = ""
    # 按空行拆分成块
    blocks = re.split(r"\n\s*\n", body_text)
    for blk in blocks:
        blk_clean = blk.strip()
        if not blk_clean:
            continue
        if "【テレビ】" in blk_clean:
            section_cat = "TV"
        elif "【ラジオ】" in blk_clean:
            section_cat = "RADIO"
        elif "【雑誌】" in blk_clean or "【雑誌連載】" in blk_clean or "【書籍】" in blk_clean:
            section_cat = "MAGAZINE"
        elif "【WEB】" in blk_clean or "【配信】" in blk_clean:
            section_cat = "WEB"
        elif "【ライブ】" in blk_clean or "【イベント】" in blk_clean:
            section_cat = "EVENT"

        # 在块内按日期行再切分（防止多条挤在同一个空行块里）
        sub_blocks = re.split(r"(?=(?:^|\n)\d{1,2}/\d{1,2}\s*[\(（][月火水木金土日])", blk_clean)
        for sb in sub_blocks:
            sb = sb.strip()
            if not sb:
                continue
            # 支持「毎週火曜」等常规节目自动展开至 2027 年
            m_weekly = re.search(r"毎週\s*([月火水木金土日])曜", sb)
            if m_weekly and not re.search(r"\d{1,2}/\d{1,2}", sb):
                wd_map = {"月": 0, "火": 1, "水": 2, "木": 3, "金": 4, "土": 5, "日": 6}
                wd = wd_map[m_weekly.group(1)]
                _, _, start_time, end_time = parse_jp_datetime(sb, fallback_dt)
                title = extract_clean_title(sb, members)
                cat = "DRAMA" if detect_category(sb) == "DRAMA" else (section_cat or detect_category(sb))
                cur = fallback_dt.date()
                # 日剧按一季（约 11 周）展开，常规综艺/广播展开至 2027 年底
                until_day = (cur + timedelta(days=77)) if cat == "DRAMA" else datetime(2027, 12, 31).date()
                while cur <= until_day:
                    if cur.weekday() == wd:
                        d_str = cur.strftime("%Y-%m-%d")
                        events.append({
                            "id": make_event_id("official", d_str, title),
                            "title": title,
                            "date": d_str,
                            "end_date": "",
                            "start_time": start_time,
                            "end_time": end_time,
                            "timezone": "JST",
                            "category": cat,
                            "source": "official",
                            "source_handle": "EXILE TRIBE mobile",
                            "venue": detect_venue(sb),
                            "members": detect_members(sb, members),
                            "details": "常规固定节目（自动展开至 2027 年）",
                            "description": clean_x_noise(sb, keep_newlines=True)[:400],
                            "url": detail_url,
                        })
                    cur += timedelta(days=1)
                continue

            # 支持「毎月4日発売」「隔月12日発売」等杂志连载自动展开至 2027 年
            m_monthly = re.search(r"(毎月|隔月)\s*(\d{1,2})\s*日", sb)
            if m_monthly and not re.search(r"\d{1,2}/\d{1,2}", sb):
                step_months = 2 if m_monthly.group(1) == "隔月" else 1
                day_num = int(m_monthly.group(2))
                title = extract_clean_title(sb, members)
                cat = section_cat or "MAGAZINE"
                y, m = fallback_dt.year, fallback_dt.month
                while y < 2028:
                    try:
                        d_obj = datetime(y, m, day_num).date()
                        if d_obj >= fallback_dt.date():
                            d_str = d_obj.strftime("%Y-%m-%d")
                            events.append({
                                "id": make_event_id("official", d_str, title),
                                "title": title,
                                "date": d_str,
                                "end_date": "",
                                "start_time": "",
                                "end_time": "",
                                "timezone": "JST",
                                "category": cat,
                                "source": "official",
                                "source_handle": "EXILE TRIBE mobile",
                                "venue": detect_venue(sb),
                                "members": detect_members(sb, members),
                                "details": f"{m_monthly.group(1)}{day_num}日発売（自动展开至 2027 年）",
                                "description": clean_x_noise(sb, keep_newlines=True)[:400],
                                "url": detail_url,
                            })
                    except ValueError:
                        pass
                    m += step_months
                    while m > 12:
                        m -= 12
                        y += 1
                continue

            if not re.search(r"\d{1,2}/\d{1,2}", sb):
                continue
            date_str, end_date_str, start_time, end_time = parse_jp_datetime(sb, fallback_dt)
            if not date_str:
                continue
            ev_venue = detect_venue(sb)
            title = format_unified_title(extract_clean_title(sb, members), ev_venue, sb)
            cat = section_cat or detect_category(sb)
            events.append({
                "id": make_event_id("official", date_str, title),
                "title": title,
                "date": date_str,
                "end_date": end_date_str,
                "start_time": start_time,
                "end_time": end_time,
                "timezone": "JST",
                "category": cat,
                "source": "official",
                "source_handle": "EXILE TRIBE mobile",
                "venue": ev_venue,
                "members": detect_members(sb, members),
                "details": extract_key_details(sb, title),
                "description": clean_x_noise(sb, keep_newlines=True)[:400],
                "url": detail_url,
            })
    return events


def fetch_tribe_mobile_news(page, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    news_url = cfg.get("tribe_mobile_news_url", "")
    if not news_url:
        return []
    members = cfg["members"]
    events: List[Dict[str, Any]] = []
    now_jst = datetime.now(JST)
    print(f"[官网新闻] 正在读取 {news_url} ...")
    try:
        page.goto(news_url, wait_until="networkidle", timeout=25000)
        time.sleep(2)
        links = page.locator("a[href*='news_id'], a[href*='/news/detail'], a[href*='detail']")
        total = links.count()
        candidate_urls: List[str] = []
        seen_hrefs = set()
        for i in range(min(total, 60)):
            el = links.nth(i)
            href = el.get_attribute("href") or ""
            txt = unicodedata.normalize("NFKC", el.inner_text() or "")
            if not href or href in seen_hrefs:
                continue
            if is_fantastics_related(txt, members):
                seen_hrefs.add(href)
                full_url = urllib.parse.urljoin("https://m.tribe-m.jp/news/", href)
                candidate_urls.append(full_url)
            if len(candidate_urls) >= 10:
                break

        # 兜底确保每月媒体汇总页（或配置中的特定新闻）也会被读取
        for extra_url in cfg.get("official_news_detail_urls", []):
            if extra_url not in candidate_urls:
                candidate_urls.append(extra_url)

        for detail_url in candidate_urls:
            try:
                page.goto(detail_url, wait_until="domcontentloaded", timeout=20000)
                time.sleep(2)
                body_text = unicodedata.normalize("NFKC", page.locator("main, article, .news-detail, body").first.inner_text(timeout=3000))
                if not is_fantastics_related(body_text, members):
                    continue
                if "メディア出演" in body_text or "【テレビ】" in body_text or "【ラジオ】" in body_text:
                    events.extend(parse_media_summary_page(body_text, detail_url, members, now_jst))
                    continue

                date_str, end_date_str, start_time, end_time = parse_jp_datetime(body_text, now_jst)
                if not date_str:
                    continue
                title = extract_clean_title(body_text, members)
                events.append({
                    "id": make_event_id("official", date_str, title),
                    "title": title,
                    "date": date_str,
                    "end_date": end_date_str,
                    "start_time": start_time,
                    "end_time": end_time,
                    "timezone": "JST",
                    "category": detect_category(body_text),
                    "source": "official",
                    "source_handle": "EXILE TRIBE mobile",
                    "venue": detect_venue(body_text),
                    "members": detect_members(body_text, members),
                    "details": extract_key_details(body_text, title),
                    "description": clean_x_noise(body_text, keep_newlines=True)[:500],
                    "url": detail_url,
                })
            except Exception:
                continue
        print(f"  -> 匹配 {len(candidate_urls)} 条相关新闻，提取出 {len(events)} 条日程")
    except Exception as e:
        print(f"[官网新闻] 读取失败: {e}")
    return events


def parse_live_tour_page(body_text: str, detail_url: str, members: List[str], default_year: int = 2027) -> List[Dict[str, Any]]:
    """解析巡演特设页/公演日程汇总页（如 FANTASTICS LIVE TOUR 2027），提取每一场公演日期、会场与开场/开演时间。"""
    norm = unicodedata.normalize("NFKC", body_text)
    events: List[Dict[str, Any]] = []

    # 提取巡演主标题
    m_tour_title = re.search(r"(FANTASTICS\s+(?:LIVE\s+TOUR|ARENA\s+TOUR|FAN\s*CLUB\s+EVENT)[^\n『』「」]{0,45})", norm, re.IGNORECASE)
    m_br_title = re.search(r"[『「]([^』」]*?(?:LIVE|TOUR|PROMISE|FANTASTICS)[^』」]*)[』」]", norm, re.IGNORECASE)
    base_title = m_br_title.group(1).strip() if m_br_title else (m_tour_title.group(1).strip() if m_tour_title else "FANTASTICS LIVE")
    if not base_title.startswith("『"):
        base_title = f"『{base_title}』"

    if "2027" in norm:
        default_year = 2027

    lines = [ln.strip() for ln in norm.splitlines() if ln.strip()]
    current_pref = ""
    current_venue = ""

    i = 0
    while i < len(lines):
        ln = lines[i]
        m_pref_venue = re.match(r"^[\[【]([^\]】]{2,6})[\]】]\s+(.+)$", ln)
        if m_pref_venue and not any(k in m_pref_venue.group(1) for k in ["テレビ", "ラジオ", "雑誌", "注意", "詳細", "料金", "チケット", "公演", "スケジュール", "全席", "お問"]):
            current_pref = m_pref_venue.group(1).strip()
            current_venue = m_pref_venue.group(2).replace("★追加公演★", "").strip()
            i += 1
            continue

        m_pref = re.match(r"^[\[【]([^\]】]{2,6})[\]】]$", ln)
        if m_pref and not any(k in m_pref.group(1) for k in ["テレビ", "ラジオ", "雑誌", "注意", "詳細", "料金", "チケット", "公演", "スケジュール", "全席", "お問"]):
            current_pref = m_pref.group(1).strip()
            i += 1
            continue

        m_v_line = re.match(r"^(?:会場|場所)\s*[:：]\s*(.+)$", ln)
        if m_v_line:
            current_venue = m_v_line.group(1).strip()

        # 匹配公演日期行：2027/2/21(日) 或 2/21(日) 或 6月13日(日)
        m_dt = re.search(r"(?:(202[6-8])\s*[年/\-\.])?\s*(\d{1,2})\s*[月/\.]\s*(\d{1,2})\s*日?\s*[\(（][月火水木金土日][^\)）]*[\)）]", ln)
        if m_dt:
            y = int(m_dt.group(1)) if m_dt.group(1) else default_year
            mo, da = int(m_dt.group(2)), int(m_dt.group(3))
            if 1 <= mo <= 12 and 1 <= da <= 31:
                # 观察当前行及后续 3 行提取 開場/開演 与 会場
                window_lines = lines[i:min(i + 4, len(lines))]
                window_text = "\n".join(window_lines)
                if any(k in window_text for k in ["開場", "開演", "ホール", "アリーナ", "ドーム", "会館", "劇場", "メッセ", "スタジアム"]):
                    date_str = f"{y:04d}-{mo:02d}-{da:02d}"
                    m_open = re.search(r"開場\s*(\d{1,2}:\d{2})", window_text)
                    m_start = re.search(r"開演\s*(\d{1,2}:\d{2})", window_text)
                    start_t = m_start.group(1) if m_start else (m_open.group(1) if m_open else "")
                    if start_t and len(start_t.split(":")[0]) == 1:
                        start_t = "0" + start_t

                    v_found = ""
                    m_v2 = re.search(r"(?:会場|場所)\s*[:：]\s*([^\n]+)", window_text)
                    if m_v2:
                        v_found = m_v2.group(1).strip()
                    else:
                        for wln in window_lines:
                            if any( suffix in wln for suffix in ["ホール", "アリーナ", "ドーム", "会館", "劇場", "メッセ", "スタジアム", "パシフィコ", "武道館", "ガーデン"]):
                                if not re.search(r"\d{1,2}:\d{2}", wln):
                                    v_found = re.sub(r"^(?:会場|場所)\s*[:：]\s*", "", wln).strip()
                                    break
                    final_venue = v_found or current_venue or current_pref
                    if current_pref and final_venue and current_pref not in final_venue:
                        final_venue = f"{current_pref}・{final_venue}"

                    open_start_note = " / ".join(filter(None, [
                        f"開場 {m_open.group(1)}" if m_open else "",
                        f"開演 {m_start.group(1)}" if m_start else ""
                    ]))
                    ev_title = f"{base_title} ({current_pref})" if current_pref and current_pref not in base_title else base_title
                    desc_full = "\n".join(filter(None, [ev_title, f"日程：{date_str}", open_start_note, f"会場：{final_venue}" if final_venue else "", window_text]))
                    events.append({
                        "id": make_event_id("tour", date_str, f"{base_title}|{start_t}"),
                        "title": ev_title,
                        "date": date_str,
                        "end_date": "",
                        "start_time": start_t,
                        "end_time": "",
                        "timezone": "JST",
                        "category": "LIVE",
                        "source": "official",
                        "source_handle": "LDH / LIVE TOUR",
                        "venue": final_venue,
                        "members": ["全員"],
                        "details": open_start_note,
                        "description": desc_full[:800],
                        "url": detail_url,
                    })
        i += 1
    return events


def fetch_official_2027_tours(page, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """扫描 LDH 官网、EXILE TRIBE mobile LIVE 页与 FC 新闻列表，抓取已公布的 2027 巡演及大型日程。"""
    members = cfg["members"]
    events: List[Dict[str, Any]] = []
    entry_pages = [
        "https://www.ldh.co.jp/management/fantastics/",
        "https://m.tribe-m.jp/live",
        "https://fnt.exfamily.jp/s/ldh06/page/live?ima=0000",
        "https://fnt.exfamily.jp/s/ldh06/news/list?ima=0000",
    ]
    tour_urls: List[str] = []
    seen = set()
    print("[2027 巡演/官方日程] 正在扫描官网与 FC 巡演公告 ...")

    for ep in entry_pages:
        try:
            page.goto(ep, wait_until="domcontentloaded", timeout=25000)
            time.sleep(2.5)
            links = page.locator("a[href]")
            cnt = min(links.count(), 200)
            for idx in range(cnt):
                el = links.nth(idx)
                href = el.get_attribute("href") or ""
                txt = unicodedata.normalize("NFKC", el.inner_text() or "").strip()
                if not href or href.startswith("javascript"):
                    continue
                full = urllib.parse.urljoin(ep, href)
                if full in seen:
                    continue
                # 匹配包含 2027 / LIVE TOUR / PROMISE / ARENA / HALL 的相关链接
                hay_link = (txt + " " + href).upper()
                if any(k in hay_link for k in ["2027", "LIVE TOUR", "LIVE_TOUR", "PROMISE", "TOUR", "ARENA", "公演", "スケジュール"]) and (
                    "fnt.exfamily.jp" in ep or "fantastics" in ep or "fantastics" in full.lower() or is_fantastics_related(txt, members)
                ):
                    seen.add(full)
                    tour_urls.append(full)
                if len(tour_urls) >= 30:
                    break
        except Exception:
            continue

    for t_url in tour_urls:
        try:
            page.goto(t_url, wait_until="domcontentloaded", timeout=20000)
            time.sleep(2)
            body_text = unicodedata.normalize("NFKC", page.locator("body").inner_text(timeout=4000))
            if "FANTASTICS" not in body_text.upper() and "fnt.exfamily.jp" not in t_url:
                continue
            parsed = parse_live_tour_page(body_text, t_url, members)
            if parsed:
                events.extend(parsed)
        except Exception:
            continue

    print(f"  -> 从巡演/公告页提取出 {len(events)} 场公演日程")
    return events


def fetch_fc_schedule(page, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    base_url = cfg.get("fc_schedule_base_url", "")
    if not base_url:
        return []
    members = cfg["members"]
    now_jst = datetime.now(JST)
    print(f"[FC 日程] 正在按月读取 {base_url} (覆盖至 2027年12月) ...")

    # 构建从当月到 2027年12月 的所有月份列表
    months_to_fetch: List[Tuple[int, int]] = []
    cy, cm = now_jst.year, now_jst.month
    while (cy, cm) <= (2027, 12):
        months_to_fetch.append((cy, cm))
        cm += 1
        if cm > 12:
            cm = 1
            cy += 1

    events: List[Dict[str, Any]] = []
    known_cats = {"TV", "RADIO", "LIVE", "EVENT", "MAGAZINE", "RELEASE", "WEB", "GOODS", "OTHER", "STAGE", "MOVIE", "BIRTHDAY", "ANNIVERSARY", "FANCLUB", "TICKET"}
    weekdays = {"MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"}

    for idx_m, (target_year, target_month) in enumerate(months_to_fetch):
        target_url = f"{base_url}?ima=0000&date={target_year:04d}-{target_month:02d}-01"
        before_cnt = len(events)
        try:
            page.goto(target_url, wait_until="networkidle", timeout=25000)
            time.sleep(1.6)
            body_text = unicodedata.normalize("NFKC", page.locator("body").inner_text(timeout=5000))
        except Exception as e:
            print(f"[FC 日程] {target_year}-{target_month:02d} 读取失败: {e}")
            continue

        lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()]
        # 校验页面实际显示的年月，若 date= 未触发翻月则用 dy= 参数或次月按钮兜底
        sched_idx = lines.index("SCHEDULE") if "SCHEDULE" in lines else -1
        if sched_idx >= 0 and sched_idx + 2 < len(lines):
            shown_y, shown_m = lines[sched_idx + 1], lines[sched_idx + 2]
            if shown_y.isdigit() and shown_m.isdigit() and (int(shown_y), int(shown_m)) != (target_year, target_month):
                try:
                    ym_compact = f"{target_year:04d}{target_month:02d}"
                    page.goto(f"{base_url}?ima=0000&dy={ym_compact}", wait_until="networkidle", timeout=20000)
                    time.sleep(1.5)
                    body_text = unicodedata.normalize("NFKC", page.locator("body").inner_text(timeout=5000))
                    lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()]
                except Exception:
                    pass
        current_date = ""
        current_ev: Optional[Dict[str, Any]] = None
        extra_desc_lines: List[str] = []

        def flush_current():
            nonlocal current_ev, extra_desc_lines
            if current_ev and current_ev.get("title"):
                if extra_desc_lines:
                    full_desc = "\n".join([current_ev["title"]] + extra_desc_lines)
                    current_ev["description"] = full_desc[:800]
                    if not current_ev["venue"]:
                        current_ev["venue"] = detect_venue(full_desc)
                events.append(current_ev)
            current_ev = None
            extra_desc_lines = []

        i = 0
        while i < len(lines):
            ln = lines[i]

            # 1. 识别拆成 4 行的日期头: ['12', '.', '01', 'TUE']
            if (
                i + 3 < len(lines)
                and re.match(r"^\d{1,2}$", ln)
                and lines[i + 1] == "."
                and re.match(r"^\d{1,2}$", lines[i + 2])
                and lines[i + 3].upper() in weekdays
            ):
                flush_current()
                m_num, d_num = int(ln), int(lines[i + 2])
                if m_num == target_month and 1 <= d_num <= 31:
                    current_date = f"{target_year:04d}-{m_num:02d}-{d_num:02d}"
                else:
                    current_date = ""
                i += 4
                continue

            # 兼容单行日期头 "12.24 THU"
            m_date_hdr = re.match(r"^(\d{1,2})\.(\d{1,2})\s+(?:MON|TUE|WED|THU|FRI|SAT|SUN)\b", ln, re.IGNORECASE)
            if m_date_hdr:
                flush_current()
                m_num, d_num = int(m_date_hdr.group(1)), int(m_date_hdr.group(2))
                if m_num == target_month and 1 <= d_num <= 31:
                    current_date = f"{target_year:04d}-{m_num:02d}-{d_num:02d}"
                else:
                    current_date = ""
                i += 1
                continue

            if not current_date:
                i += 1
                continue

            # 页脚结束标志
            if any(nav in ln for nav in ["EXILE TRIBE MAGAZINE", "PRIVACY", "利用規約", "Copyright", "©"]):
                flush_current()
                break

            # 2. 分类标签行代表新的一条日程开始
            if ln.upper() in known_cats:
                flush_current()
                raw_cat = ln.upper()
                if raw_cat == "MOVIE":
                    cat = "MOVIE"
                elif raw_cat == "STAGE":
                    cat = "EVENT"
                elif raw_cat in ("BIRTHDAY", "ANNIVERSARY"):
                    cat = "ANNIVERSARY"
                elif raw_cat == "TICKET":
                    cat = "LOTTERY"
                elif raw_cat in ("FANCLUB", "OTHER"):
                    cat = "OTHER"
                else:
                    cat = raw_cat
                current_ev = {
                    "id": "",
                    "title": "",
                    "date": current_date,
                    "end_date": "",
                    "start_time": "",
                    "end_time": "",
                    "timezone": "JST",
                    "category": cat,
                    "source": "official",
                    "source_handle": "FANTASTICS FC",
                    "venue": "",
                    "members": ["全員"],
                    "details": "",
                    "description": "",
                    "url": f"{base_url}?ima=0000&date={current_date}",
                }
                i += 1
                continue

            if current_ev is None:
                i += 1
                continue

            # 3. 时间行
            m_tr = re.match(r"^(\d{1,2}:\d{2})\s*[〜~\-−–]\s*(\d{1,2}:\d{2})$", ln)
            if m_tr:
                h1, m1 = m_tr.group(1).split(":")
                h2, m2 = m_tr.group(2).split(":")
                current_ev["start_time"] = f"{int(h1):02d}:{m1}"
                current_ev["end_time"] = f"{int(h2):02d}:{m2}"
                i += 1
                continue
            m_ts = re.match(r"^(\d{1,2}:\d{2})\s*[〜~]?$", ln)
            if m_ts:
                h1, m1 = m_ts.group(1).split(":")
                current_ev["start_time"] = f"{int(h1):02d}:{m1}"
                i += 1
                continue

            # 4. 详情/URL/标题及补充说明行
            if ln in ("+", "-", "×", ">", "詳細はこちら"):
                i += 1
                continue
            if ln.startswith("http://") or ln.startswith("https://"):
                current_ev["url"] = ln
                i += 1
                continue
            if ln.startswith("出演:") or ln.startswith("出演："):
                current_ev["details"] = ln
                current_ev["members"] = detect_members(ln, members)
                extra_desc_lines.append(ln)
                i += 1
                continue

            if not current_ev["title"]:
                ev_venue = detect_venue(ln)
                formatted = format_unified_title(ln, ev_venue, ln)
                # 细分 FC 里的电视剧或抽选分类
                refined_cat = detect_category(ln)
                if current_ev["category"] == "TV" and refined_cat == "DRAMA":
                    current_ev["category"] = "DRAMA"
                elif current_ev["category"] in ("OTHER", "EVENT") and refined_cat == "LOTTERY":
                    current_ev["category"] = "LOTTERY"
                current_ev["title"] = formatted
                current_ev["id"] = make_event_id("fc", current_date, formatted)
                current_ev["venue"] = ev_venue
                current_ev["members"] = detect_members(ln, members)
                current_ev["description"] = ln
            else:
                extra_desc_lines.append(ln)
                if "開演" in ln and not current_ev["start_time"]:
                    m_st = re.search(r"開演\s*(\d{1,2}:\d{2})", ln)
                    if m_st:
                        h1, m1 = m_st.group(1).split(":")
                        current_ev["start_time"] = f"{int(h1):02d}:{m1}"

            i += 1

        flush_current()

    print(f"  -> 从 FC 日程页 (至 2027-12) 共提取出 {len(events)} 条日程")
    return events


BANGUMI_REGIONS = [
    "東京", "札幌", "福島", "長野", "新潟", "愛知", "静岡", "大阪", "広島", "山口", "福岡"
]


def fetch_bangumi_special(page, cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    从 bangumi.org 抓取 11 个指定地区中节目名为 'FANTASTICS スペシャル' 且内容含 'メッセージ' 的节目。
    同一日期/时间重复时以「東京」为准。
    """
    url = cfg.get("bangumi_url", "")
    if not url:
        return []
    members = cfg["members"]
    now_jst = datetime.now(JST)
    by_slot: Dict[str, Dict[str, Any]] = {}
    print(f"[Music Japan / 番组表] 正在按地区读取 {url} ...")

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        for region in BANGUMI_REGIONS:
            try:
                # 尝试通过页面上的地区下拉框或地区按钮切换地区
                switched = False
                sel = page.locator("select").filter(has_text="東京")
                if sel.count() > 0:
                    opt = sel.first.locator(f"option:has-text('{region}')")
                    if opt.count() > 0:
                        val = opt.first.get_attribute("value")
                        if val is not None:
                            sel.first.select_option(val)
                            switched = True
                if not switched:
                    reg_btn = page.locator(f"a:has-text('{region}'), button:has-text('{region}')")
                    if reg_btn.count() > 0:
                        reg_btn.first.click(timeout=2000)
                        switched = True
                if switched:
                    time.sleep(1.5)
            except Exception:
                pass

            items = page.locator("a:has-text('スペシャル'), li:has-text('スペシャル'), tr:has-text('スペシャル')")
            count = min(items.count(), 40)
            for i in range(count):
                el = items.nth(i)
                raw = unicodedata.normalize("NFKC", el.inner_text() or "").strip()
                if not raw or not re.search(r"FANTASTICS\s*スペシャル", raw) or len(raw) > 500:
                    continue
                detail_text = raw
                detail_url = url
                # 若列表页未直接写出「メッセージ」，尝试点进该节目详情页检查
                if "メッセージ" not in detail_text:
                    try:
                        href = el.get_attribute("href", timeout=1000)
                        if not href:
                            a_loc = el.locator("a").first
                            href = a_loc.get_attribute("href", timeout=1000) if a_loc else ""
                        if href:
                            detail_url = urllib.parse.urljoin("https://bangumi.org", href)
                            dpage = page.context.new_page()
                            dpage.goto(detail_url, wait_until="domcontentloaded", timeout=15000)
                            time.sleep(1)
                            detail_text = unicodedata.normalize("NFKC", dpage.locator("body").inner_text(timeout=3000))
                            dpage.close()
                    except Exception:
                        pass
                if "メッセージ" not in detail_text:
                    continue
                date_str, end_date_str, start_time, end_time = parse_jp_datetime(raw + "\n" + detail_text, now_jst)
                if not date_str:
                    continue

                slot_key = f"{date_str}|{start_time}"
                # 因为列表里「東京」排在第一位，已有同档期则跳过（重复的以东京为准）
                if slot_key in by_slot:
                    continue

                ev_venue = detect_venue(raw) or region
                if region not in ev_venue:
                    ev_venue = f"{ev_venue} ({region})" if ev_venue else region
                title = format_unified_title("FANTASTICS スペシャル", detect_venue(raw), raw)
                by_slot[slot_key] = {
                    "id": make_event_id("bangumi", date_str, f"{title}|{start_time}"),
                    "title": title,
                    "date": date_str,
                    "end_date": end_date_str,
                    "start_time": start_time,
                    "end_time": end_time,
                    "timezone": "JST",
                    "category": "TV",
                    "source": "official",
                    "source_handle": "bangumi.org",
                    "venue": ev_venue,
                    "members": detect_members(detail_text, members),
                    "details": f"[{region}] {clean_x_noise(raw)[:100]}",
                    "description": clean_x_noise(detail_text, keep_newlines=True)[:400],
                    "url": detail_url,
                }
        print(f"  -> 共提取出 {len(by_slot)} 条符合条件(FANTASTICS スペシャル + メッセージ)的节目")
    except Exception as e:
        print(f"[Music Japan / 番组表] 读取失败: {e}")
    return list(by_slot.values())


def fetch_x_and_ig_with_playwright(cfg: Dict[str, Any], visible: bool = False) -> List[Dict[str, Any]]:
    if not AUTH_DIR.exists():
        print("[提示] 未找到本地登录态 (.auth/browser_profile)，跳过 X / Instagram 抓取。")
        print("请先运行: python scripts/fetch_schedules.py --login")
        return []

    from playwright.sync_api import sync_playwright

    members = cfg["members"]
    collected: List[Dict[str, Any]] = []

    with sync_playwright() as p:
        ctx = launch_browser_context(p, headless=not visible)
        page = ctx.new_page()

        # 0. 抓取官网新闻、2027 巡演页、FC 全年日程与 bangumi.org 节目表
        collected.extend(fetch_tribe_mobile_news(page, cfg))
        collected.extend(fetch_official_2027_tours(page, cfg))
        collected.extend(fetch_fc_schedule(page, cfg))
        collected.extend(fetch_bangumi_special(page, cfg))

        # 1. 抓取指定 X 账号
        for acc in cfg.get("x_accounts", []):
            handle = acc["handle"]
            url = f"https://x.com/{handle}"
            print(f"[X 账号] 正在读取 @{handle} ...")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                time.sleep(3)
                scroll_times = 3 if handle == "fantastics_fext" else 2
                for _ in range(scroll_times):
                    page.mouse.wheel(0, 1200)
                    time.sleep(1.2)
                collected.extend(extract_x_tweets_from_page(
                    page, f"@{handle}", members, limit=24 if handle == "fantastics_fext" else 15,
                    require_fantastics=bool(acc.get("filter_fantastics", False))
                ))
            except Exception as e:
                print(f"[X 账号] @{handle} 读取失败: {e}")

        # 2. 抓取 X Tag / 出演关键词搜索（Live 最新）
        for q in cfg.get("x_search_queries", []):
            encoded = urllib.parse.quote(q)
            url = f"https://x.com/search?q={encoded}&src=typed_query&f=live"
            print(f"[X 搜索] {q} ...")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                time.sleep(3)
                page.mouse.wheel(0, 1200)
                time.sleep(1.2)
                collected.extend(extract_x_tweets_from_page(page, "X Tag检索", members, limit=20))
            except Exception as e:
                print(f"[X 搜索] 失败: {e}")

        # 3. 抓取 Instagram 公开账号最新帖文文案
        for ig_handle in cfg.get("instagram_accounts", []):
            url = f"https://www.instagram.com/{ig_handle}/"
            print(f"[Instagram] 正在读取 @{ig_handle} ...")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                time.sleep(3)
                links = page.locator("a[href*='/p/'], a[href*='/reel/']")
                post_urls = []
                for idx in range(min(links.count(), 4)):
                    href = links.nth(idx).get_attribute("href")
                    if href:
                        post_urls.append(f"https://www.instagram.com{href}")
                print(f"  -> 找到 {len(post_urls)} 条 IG 帖文链接")

                now_jst = datetime.now(JST)
                for p_url in post_urls:
                    page.goto(p_url, wait_until="domcontentloaded", timeout=20000)
                    time.sleep(2)
                    caption = ""
                    try:
                        caption = page.locator("h1").first.inner_text(timeout=2000)
                    except Exception:
                        pass
                    if not caption:
                        continue
                    date_str, end_date_str, start_time, end_time = parse_jp_datetime(caption, now_jst)
                    if date_str:
                        collected.append({
                            "id": make_event_id("instagram", date_str, caption),
                            "title": summarize_title(caption),
                            "date": date_str,
                            "end_date": end_date_str,
                            "start_time": start_time,
                            "end_time": end_time,
                            "timezone": "JST",
                            "category": detect_category(caption),
                            "source": "instagram",
                            "source_handle": f"@{ig_handle}",
                            "venue": "",
                            "members": detect_members(caption, members),
                            "description": caption[:240],
                            "url": p_url,
                        })
            except Exception as e:
                print(f"[Instagram] @{ig_handle} 读取失败: {e}")

        ctx.close()
    return collected


def dedup_key(ev: Dict[str, Any]) -> str:
    norm_title = re.sub(r"[\s\.。、,!！?？「」『』#]", "", ev.get("title", "").lower())
    return f"{ev.get('date', '')}|{norm_title[:24]}"


def event_score(ev: Dict[str, Any]) -> Tuple[int, int, int, int]:
    is_official_site = 1 if ev.get("source") == "official" else 0
    is_group_or_member = 1 if ev.get("source_handle") in ("@fantastics_fext", "@fantastics_live", "@taiki__official", "@yuseiyagi_YY", "EXILE TRIBE mobile", "FANTASTICS FC") else 0
    has_time = 1 if ev.get("start_time") else 0
    has_venue = 1 if ev.get("venue") else 0
    return (is_official_site, has_time, is_group_or_member, has_venue)


def time_to_minutes(t: str) -> Optional[int]:
    if not t or ":" not in t:
        return None
    try:
        h, m = t.split(":")[:2]
        return int(h) * 60 + int(m)
    except Exception:
        return None


def norm_for_compare(s: str) -> str:
    return re.sub(r"[\s\.。、,!！?？「」『』()（）#【】\[\]〜~\-]", "", unicodedata.normalize("NFKC", s).lower())


def extract_core_quotes(s: str) -> List[str]:
    return [norm_for_compare(m) for m in re.findall(r"[『「]([^』」]{4,40})[』」]", s) if len(norm_for_compare(m)) >= 5]


def is_same_event(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    if a.get("date") != b.get("date"):
        return False
    # 同日昼/夜两场 LIVE（开演时间不同）不合并
    if a.get("category") == "LIVE" and b.get("category") == "LIVE":
        ta = time_to_minutes(a.get("start_time", ""))
        tb = time_to_minutes(b.get("start_time", ""))
        if ta is not None and tb is not None and abs(ta - tb) >= 60:
            return False
    na = norm_for_compare(a.get("title", ""))
    nb = norm_for_compare(b.get("title", ""))
    if na and nb:
        if na == nb or (len(na) >= 4 and len(nb) >= 4 and (na in nb or nb in na)):
            return True
        if SequenceMatcher(None, na, nb).ratio() >= 0.72:
            return True
        # 同日且包含相同的书名号核心活动/剧名（如「超東京拡張展2.0」「ダウト -15年目の復讐-」）视为同一事件
        qa = extract_core_quotes(a.get("title", ""))
        qb = extract_core_quotes(b.get("title", ""))
        for q in qa:
            if q in nb:
                return True
        for q in qb:
            if q in na:
                return True
    if a.get("category") in ("TV", "RADIO") and a.get("category") == b.get("category"):
        if a.get("venue") and a.get("venue") == b.get("venue"):
            ta = time_to_minutes(a.get("start_time", ""))
            tb = time_to_minutes(b.get("start_time", ""))
            if ta is None or tb is None or abs(ta - tb) <= 30:
                return True
    return False


def merge_and_save(new_events: List[Dict[str, Any]]):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    json_path = DATA_DIR / "schedules.json"
    js_path = DATA_DIR / "schedules.js"

    existing_events: List[Dict[str, Any]] = []
    excluded_ids: set = set()
    if json_path.exists():
        old = json.loads(json_path.read_text(encoding="utf-8"))
        excluded_ids = set(old.get("excluded_ids", []))
        if not old.get("is_demo_data", False):
            existing_events = old.get("events", [])

    merged = {ev["id"]: ev for ev in existing_events if ev.get("id") not in excluded_ids}
    for ev in new_events:
        if ev.get("id") in excluded_ids:
            continue
        # 若用户在管理员模式手动修改过该条日程，则保留用户的修改不被自动抓取覆盖
        if ev.get("id") in merged and merged[ev["id"]].get("manual_edited"):
            continue
        merged[ev["id"]] = ev

    if not merged:
        print("本次未抓取到新日程，保留现有 schedules.json。")
        return

    # 电视剧 (DRAMA) 规则：
    # 1) 不设为 90 天连续跨日 end_date，改为按“每周固定星期几”播出一季（约 11 集）；
    # 2) 若检测到某部剧在某日标注了「最終話 / 最終回」，自动截断该日期之后所有自动展开的集数。
    drama_final_dates: Dict[str, str] = {}
    for ev in merged.values():
        hay = f"{ev.get('title', '')} {ev.get('details', '')} {ev.get('description', '')}"
        if any(k in hay for k in ["最終話", "最終回"]) and ev.get("date"):
            for q in extract_core_quotes(ev.get("title", "")):
                if q not in drama_final_dates or ev["date"] < drama_final_dates[q]:
                    drama_final_dates[q] = ev["date"]

    # 清除所有 DRAMA 的误设跨日 end_date，并删除已完结日剧在最終話之后的自动展开条目
    drama_seeds: Dict[str, Dict[str, Any]] = {}
    for eid in list(merged.keys()):
        ev = merged[eid]
        if ev.get("category") == "DRAMA" or "ドラマ" in ev.get("title", ""):
            if ev.get("category") == "DRAMA":
                ev["end_date"] = ""
            n_title = norm_for_compare(ev.get("title", ""))
            cut_date = None
            for q, fd in drama_final_dates.items():
                if q in n_title:
                    cut_date = fd
                    break
            if cut_date and ev.get("date", "") > cut_date:
                del merged[eid]
                continue
            if ev.get("category") == "DRAMA" and not cut_date and ev.get("date"):
                # 记录每部尚未完结新剧的最早首播集，用于按周展开一季（11集）
                key = n_title
                if key not in drama_seeds or ev["date"] < drama_seeds[key]["date"]:
                    drama_seeds[key] = ev

    for seed in drama_seeds.values():
        try:
            start_d = datetime.strptime(seed["date"], "%Y-%m-%d").date()
        except Exception:
            continue
        # 若该剧目前仅有首播 1 集（如新番日剧），按同星期展开 11 集（一季）
        same_drama_dates = [e["date"] for e in merged.values() if norm_for_compare(e.get("title", "")) == norm_for_compare(seed["title"])]
        if len(same_drama_dates) == 1 and "大河ドラマ" not in seed.get("title", ""):
            for wk in range(1, 11):
                ep_d = (start_d + timedelta(days=7 * wk)).strftime("%Y-%m-%d")
                ep_id = make_event_id("drama_weekly", ep_d, seed["title"])
                if ep_id in excluded_ids or ep_id in merged:
                    continue
                ep = dict(seed)
                ep["id"] = ep_id
                ep["date"] = ep_d
                ep["end_date"] = ""
                ep["details"] = (seed.get("details") or "") + (" ・" if seed.get("details") else "") + f"每周固定播出（第{wk + 1}周 / 共一季）"
                merged[ep_id] = ep

    # 成员字段自检：若标记为「全員」但标题/说明中明确写了具体成员（如 登壇:木村慧人 / 掲載:世界…），自动修正为具体成员
    all_members = ["世界", "佐藤大樹", "澤本夏輝", "瀬口黎弥", "堀夏喜", "木村慧人", "八木勇征", "中島颯太"]
    for ev in merged.values():
        if ev.get("members") == ["全員"]:
            hay = f"{ev.get('title', '')}\n{ev.get('details', '')}\n{ev.get('description', '')}"
            found_m = [m for m in all_members if m in hay]
            if 0 < len(found_m) < 8 and not any(k in hay for k in ["出演:FANTASTICS", "出演：FANTASTICS", "FANTASTICS（全員）", "FANTASTICS全員", "FANTASTICSメンバー"]):
                ev["members"] = found_m

    # 跨渠道统一去重（标题高度相似 / 包含，或同日同台同档期 -> 只保留 1 条）
    deduped: List[Dict[str, Any]] = []
    for ev in merged.values():
        matched_idx = None
        for idx, kept in enumerate(deduped):
            if is_same_event(ev, kept):
                matched_idx = idx
                break
        if matched_idx is None:
            deduped.append(ev)
        elif event_score(ev) > event_score(deduped[matched_idx]):
            deduped[matched_idx] = ev

    sorted_events = sorted(deduped, key=lambda x: (x["date"], x.get("start_time", "")))
    payload = {
        "group": "FANTASTICS from EXILE TRIBE",
        "last_updated": datetime.now(JST).isoformat(timespec="seconds"),
        "is_demo_data": False,
        "excluded_ids": sorted(excluded_ids),
        "events": sorted_events,
    }
    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(json_str, encoding="utf-8")
    js_path.write_text(f"window.FANTASTICS_SCHEDULES = {json_str};\n", encoding="utf-8")

    index_path = ROOT_DIR / "index.html"
    if index_path.exists():
        html = index_path.read_text(encoding="utf-8")
        pattern = r"<!-- EMBEDDED_DATA_START -->.*?<!-- EMBEDDED_DATA_END -->"
        replacement = f"<!-- EMBEDDED_DATA_START -->\n  <script id=\"embedded-data\">window.FANTASTICS_SCHEDULES = {json_str};</script>\n  <!-- EMBEDDED_DATA_END -->"
        if re.search(pattern, html, flags=re.DOTALL):
            index_path.write_text(re.sub(pattern, lambda _: replacement, html, flags=re.DOTALL), encoding="utf-8")

    print(f"更新完成：共 {len(sorted_events)} 条日程 -> {json_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--login", action="store_true", help="打开浏览器手动登录 X 与 Instagram")
    parser.add_argument("--visible", action="store_true", help="显示浏览器窗口运行抓取（用于排查问题）")
    args = parser.parse_args()

    if args.login:
        run_playwright_login()
        return

    cfg = load_config()
    all_events: List[Dict[str, Any]] = []
    all_events.extend(expand_regular_shows(cfg))
    all_events.extend(fetch_youtube_rss(cfg.get("youtube_channel_id", ""), cfg["members"]))
    all_events.extend(fetch_x_and_ig_with_playwright(cfg, visible=args.visible))
    merge_and_save(all_events)


if __name__ == "__main__":
    main()
