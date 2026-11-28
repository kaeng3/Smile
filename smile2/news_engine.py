"""Offline event candidates from the existing feed. No LLM, no network."""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from .contract_identity import contract_identity, compatible_contract

KST = timezone(timedelta(hours=9))
STOP = {"특징주", "단독", "속보", "종합", "급등", "강세", "상승", "하락", "관련주", "주목", "기대"}
EVENTS = {
    "계약": ("공급계약", "수주", "계약 체결"),
    "승인": ("승인", "허가"),
    "신청": ("신청", "접수"),
    "실적": ("영업이익", "매출", "실적"),
    "투자": ("투자", "증설"),
    "정책": ("법안", "금리", "관세", "규제"),
    "임상": ("임상", "임상시험"),
    "인수": ("인수", "합병"),
}
def canonical_url(url):
    try:
        u = urlsplit(str(url or ""))
        if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password:
            return ""
        q = sorted((k,v) for k,v in parse_qsl(u.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in {"ref","fbclid","gclid"})
        return urlunsplit((u.scheme, u.netloc.lower(), u.path, urlencode(q), ""))
    except ValueError:
        return ""

def normalize(title):
    s = unicodedata.normalize("NFKC", str(title or "")).casefold()
    s = re.sub(r"\[(?:특징주|속보|단독|종합)\]", "", s)
    return " ".join(re.findall(r"[가-힣a-z0-9]+", s))

def tokens(title):
    return {t for t in normalize(title).split() if len(t)>1 and t not in STOP}

def event_types(title):
    return {k for k, words in EVENTS.items() if any(w in title for w in words)}

def parse_time(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.astimezone(KST) if d.tzinfo else None
    except (TypeError, ValueError):
        return None

def seen_time(value):
    try:
        d = datetime.fromisoformat(str(value))
        return d.astimezone(KST) if d.tzinfo else d.replace(tzinfo=KST)
    except (TypeError, ValueError):
        return None

def prepare(row):
    title = str(row.get("title") or "").strip()
    url = canonical_url(row.get("url"))
    if not title or not url:
        return None
    published = parse_time(row.get("published_at"))
    seen = parse_time(row.get("observed_at")) or seen_time(row.get("seen"))
    if not (published or seen):
        return None
    stocks = []
    for s in row.get("stocks") or []:
        if isinstance(s,(list,tuple)) and len(s)==2 and re.fullmatch(r"[0-9A-Z]{6}", str(s[1])):
            stocks.append([str(s[0]),str(s[1])])
    score = row.get("score", 0)
    try:
        score = float(score)
        if not (-1e6 < score < 1e6):
            score = 0
    except (ValueError,TypeError):
        score = 0
    host=urlsplit(url).hostname or ""
    link_kind="aggregator" if host=="news.google.com" or row.get("source_kind")=="media_probe_aggregator" else "portal" if host in ("n.news.naver.com","news.naver.com","v.daum.net","news.daum.net") else "source_url"
    return {"title":title,"url":url,"link_kind":link_kind,"press":str(row.get("press") or urlsplit(url).hostname),
            "source_feed":str(row.get("source_feed") or ""),
            "source_kind":str(row.get("source_kind") or "news_metadata"),
            "published_at":published.isoformat() if published else None,
            "publication_basis":row.get("publication_basis") if published and row.get("publication_basis") in ("feed_published_field","article_published_metadata") else None,
            "seen_at":seen.isoformat() if seen else None,
            "category":str(row.get("cat") or "기타"),"score":score,
            "stocks":stocks,"themes":[str(t) for t in row.get("themes") or []],
            "event_types":sorted(event_types(title)),
            "retention_reasons":[v for v in (row.get("retention_reasons") or []) if v in ("corporate","biotech","market","policy")]}

def clock(a):
    return parse_time(a["published_at"]) or parse_time(a["seen_at"])

def signature(text):
    return re.findall(r"[+-]?\d[\d,.]*(?:%|억원|억|조원|조|만|원|달러)?",text)

def stage(text):
    return {x for x in ("↑","↓","검토","추진","신청","승인","허가","부인","철회","취소","완료","중단","예정","반려","체결","증가","감소","상승","하락","흑자전환","적자전환") if x in text}

def privacy_incident(title):
    text=normalize(title)
    if not re.search(r"개인\s*정보|개인\s*데이터",text) or not re.search(r"유출|노출",text):
        return None
    # Headlines starting with the affected company can omit the group prefix.
    subject=re.match(r"^([a-z0-9]*[가-힣][가-힣a-z0-9]*)\s+(?:해킹|업무\s*시스템|외부\s*침입|개인\s*정보)",text)
    if not subject:
        return None
    name={"cj올리브영":"올리브영"}.get(subject[1],subject[1])
    size=re.search(r"(\d[\d,]*)\s*명",title)
    return name,int(size[1].replace(",","")) if size else None

US_MARKET = r"(?:뉴욕\s*증시|미국\s*증시|미\s*증시|美\s*증시)"
NASDAQ_MOVE = re.compile(
    r"나스닥(?:\s*종합(?:지수)?|\s*지수)?(?:은|이)?\s*([+-]?\d+(?:\.\d+)?)\s*%"
    r"\s*(상승|급등|반등|강세|올라|↑|하락|급락|약세|내려|↓)"
)


def us_market_move(article):
    title = unicodedata.normalize("NFKC", article["title"])
    title = re.sub(r"^\[(?:속보|종합|단독|해외시황)\]\s*", "", title)
    market = re.match(rf"^(?:\[{US_MARKET}\]|{US_MARKET})", title)
    if not market:
        # Some publishers put the market label at the end of the recap.
        market = re.search(rf"\[(?:{US_MARKET}|뉴욕\s*마감)\]\s*$", title)
        if not market:
            return None
    move = NASDAQ_MOVE.search(title)
    if not move:
        return None
    subject_start = market.end() if market.start() == 0 else 0
    subject = title[subject_start:move.start()]
    if not re.search(r"(?i)\bai\b|기술주|반도체주|일제히|3대\s*지수|상승세|하락세", subject):
        return None
    if re.search(r"\d\s*%", subject):
        return None
    published = parse_time(article["published_at"])
    # 18:00 KST is before either US cash-market open and after Korean
    # morning coverage of the previous US session.
    session = (published - timedelta(hours=18)).date() if published else None
    if re.search(r"장중|개장|출발|선물|시간\s*외|프리마켓|애프터마켓|전망|예상|지난주|지난달", title):
        return session, None
    number, word = move.groups()
    direction = -1 if word in ("하락", "급락", "약세", "내려", "↓") else 1
    if number.startswith("-" if direction > 0 else "+"):
        return session, None
    return session, (direction, abs(Decimal(number)))


def editorial_title(article):
    title = unescape(unicodedata.normalize("NFKC", article["title"]))
    # Aggregators can append the publisher to the same underlying headline.
    for separator in (" - ", " – ", " | "):
        head, found, suffix = title.rpartition(separator)
        if found and suffix.strip().casefold() == article["press"].strip().casefold():
            title = head.rstrip()
            break
    title = re.sub(r"^韓(?=\s*총리)", "한", title)
    return re.sub(r"\s*\((?:종합|종합2보)\)\s*$", "", title)


KOREAN_COUNT = re.compile(
    r"(?<![\d.])(?:(\d+(?:\.\d+)?)\s*만\s*)?"
    r"(?:(\d+)\s*천\s*)?(\d[\d,]*\s*)?(?=명|건|개|주)"
)


def normalize_title_counts(title):
    def count(match):
        ten_thousands, thousands, rest = match.groups()
        if not (ten_thousands or thousands or rest):
            return match[0]
        value = (Decimal(ten_thousands or "0") * 10000 + int(thousands or "0") * 1000
                 + int((rest or "0").strip().replace(",", "")))
        return format(value.normalize(), "f")
    return KOREAN_COUNT.sub(count, title)


def headline_numbers(title):
    return sorted(
        (sign, Decimal(number.replace(",", "")), unit)
        for sign, number, unit in re.findall(
            r"([+-]?)(\d[\d,]*(?:\.\d+)?)\s*(%|조|억|만|원|달러|명|건|주|일|년|배)?", title
        )
    )


TITLE_CONFLICT = re.compile(
    r"반대|찬성|반박|부인|해명|거부|확정|종결|기각|인용|유죄|무죄|상고|항소|파기|취소|정정|"
    r"위험|감축|축소|확대|의혹|가능성|미확정|불발|중단|보류|실패|철회|승인|검토|예정|"
    r"첫\s*발표|최초\s*발표|과징금|손해배상|재발\s*방지|복구\s*완료|사실무근|유출\s*없|침해\s*없"
)


def title_characters(title):
    return "".join(normalize(normalize_title_counts(title)).split())


def title_character_overlap(a, b):
    # Keep shared strings, rather than counting the same syllable repeated in
    # unrelated positions. Require both a substantial overlap and a shared phrase.
    grams_a = {a[i:i+2] for i in range(len(a) - 1)}
    grams_b = {b[i:i+2] for i in range(len(b) - 1)}
    common = len(grams_a & grams_b)
    if common < 14 or common / min(len(grams_a), len(grams_b)) < 0.64:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).find_longest_match().size >= 8


def same_subject_with_shared_count(title_a, title_b, numbers_a, numbers_b):
    # A headline may omit a secondary count or express a total in rounded
    # form. Only explicit rounded person/item counts can match a nearby total.
    counted_units = {"명", "건", "개", "주"}
    counts_a = {n for n in numbers_a if n[2] in counted_units}
    counts_b = {n for n in numbers_b if n[2] in counted_units}
    if not counts_a or not counts_b or numbers_a - counts_a != numbers_b - counts_b:
        return False

    def coarse(title):
        source = re.findall(r"\d+\.\d+\s*만\s*(?:명|건|개|주)|(?:\d+만\s*)?\d[\d,]*\s*(?:명|건|개|주)(?=\s*넘)", title)
        return {n for fragment in source for n in headline_numbers(normalize_title_counts(fragment))}

    coarse_a, coarse_b = coarse(title_a), coarse(title_b)
    matches = [
        (a, b) for a in counts_a for b in counts_b
        if a == b or (a[0] == b[0] and a[2] == b[2] and (
            (a in coarse_a and a[1] % 1000 == 0 and 0 <= b[1] - a[1] < 500)
            or (b in coarse_b and b[1] % 1000 == 0 and 0 <= a[1] - b[1] < 500)
        ))
    ]
    # Both titles can omit counts, but conflicting unmatched counts on both
    # sides indicate separate reports.
    if not matches or ({a for a, _ in matches} != counts_a and {b for _, b in matches} != counts_b):
        return False

    def subject_and_words(title):
        title = re.sub(r"^(?:\[[^\]]+\]|['\"][^'\"]+['\"])\s*", "", title)
        subject = re.match(r"([0-9a-zA-Z가-힣]{3,})(?=[,\s])", title)
        if not subject:
            return "", "", set()
        letters = re.sub(r"[^a-z가-힣]", "", title[subject.end():].casefold())
        return subject[1].casefold(), letters, {letters[i:i+2] for i in range(len(letters) - 1)}

    subject_a, letters_a, words_a = subject_and_words(title_a)
    subject_b, letters_b, words_b = subject_and_words(title_b)
    common = len(words_a & words_b)
    if not subject_a or subject_a != subject_b or common < 4:
        return False
    return (common / min(len(words_a), len(words_b)) >= 0.26
            and SequenceMatcher(None, letters_a, letters_b, autojunk=False).find_longest_match().size >= 4)


def anchored_editorial_event(title):
    if re.search(r"철회|취소|번복|부인|정정|미확정|가능성|중단|보류|검토 중", title):
        return None
    organization = re.search(r"([가-힣]{2,}(?:협회|연합회))", title)
    target = re.search(r"([가-힣]{3})\s*(?:대법원장|탄핵)", title)
    if organization and target and "탄핵" in title and "우려" in title:
        return "impeachment_concern", organization[1], target[1]

    issuer = re.match(r"([\w]+)\s*,?\s+자사주", title)
    if not issuer:
        issuer = re.match(r"([\w]+)\s*,[^…]{0,42}자사주", title)
    multiplier = re.search(
        r"자사주\s*(?:일일\s*)?(?:매입|매수)\s*(?:주문량|속도)\s*(\d+|두)\s*배", title
    )
    if issuer and multiplier and not re.search(r"소각|매각|축소|감소|처분|한도|이상|미만", title):
        amount = 2 if multiplier[1] == "두" else int(multiplier[1])
        return "buyback_execution", issuer[1].casefold(), amount
    return None


def same_quantified_gap(title_a, title_b, codes_a, codes_b, numeric_a, numeric_b):
    # Reports of a target can omit the gap percentage or abbreviate the country.
    # Require the same company, market, measure and explicit time horizon.
    if len(codes_a) != 1 or codes_a != codes_b:
        return False
    names = (("중국", "中"), ("미국", "美"), ("일본", "日"), ("유럽",), ("인도",), ("한국", "韓"))
    regions_a, regions_b = (
        {region[0] for region in names if any(alias in title for alias in region)}
        for title in (title_a, title_b)
    )
    if len(regions_a) != 1 or regions_a != regions_b:
        return False
    gap = r"(원가|가격|비용|수익률)\s*(?:[\d.]+\s*%\s*)?(?:격차|차이)"
    measure_a, measure_b = (re.search(gap, title) for title in (title_a, title_b))
    if not measure_a or not measure_b or measure_a[1] != measure_b[1]:
        return False
    horizon = r"\d+\s*년\s*(?:이내|내|안|승부수)"
    if not all(re.search(horizon, title) for title in (title_a, title_b)):
        return False
    if not any(unit == "년" for _, _, unit in numeric_a & numeric_b):
        return False
    if not (numeric_a <= numeric_b or numeric_b <= numeric_a):
        return False
    return not any(re.search(r"(?:격차|차이)\s*(?:확대|벌어|늘어)", title) for title in (title_a, title_b))


def same_day_editorial(a, b):
    published_a = parse_time(a["published_at"])
    published_b = parse_time(b["published_at"])
    if not published_a or not published_b:
        return False
    same_day = published_a.date() == published_b.date()
    elapsed = abs(published_a - published_b)
    if elapsed > timedelta(hours=12):
        return False
    title_a, title_b = editorial_title(a), editorial_title(b)
    anchor_a, anchor_b = anchored_editorial_event(title_a), anchored_editorial_event(title_b)
    if anchor_a or anchor_b:
        if not same_day or anchor_a is None or anchor_a != anchor_b:
            return False
        if anchor_a[0] == "buyback_execution":
            title_a = title_a.replace("두 배", "2배")
            title_b = title_b.replace("두 배", "2배")
        return headline_numbers(title_a) == headline_numbers(title_b)

    # A light particle normalization helps match rewrites without discarding people or issuers.
    def words(title):
        title = re.sub(r"(?<=[a-zA-Z])(?=[가-힣])", " ", title)
        return tokens(re.sub(r"(\d+\s*명)(?:으)?로\b", r"\1", title))

    # Equivalent wording for a scheduled sale, distinct from an opened sale.
    title_a = re.sub(r"(분양)\s*예고", r"\1 예정", title_a)
    title_b = re.sub(r"(분양)\s*예고", r"\1 예정", title_b)
    numeric_a, numeric_b = (set(headline_numbers(normalize_title_counts(title))) for title in (title_a, title_b))
    if stage(title_a) != stage(title_b):
        return False
    # Preserve opposite assertions even when the rest of the headline is identical.
    if set(TITLE_CONFLICT.findall(title_a)) != set(TITLE_CONFLICT.findall(title_b)):
        return False
    codes_a, codes_b = ({stock[1] for stock in article["stocks"]} for article in (a, b))
    if codes_a and codes_b and not codes_a & codes_b:
        return False
    named_lead = r"^([0-9A-Za-z가-힣]{3,})\s*,"
    lead_a, lead_b = (re.match(named_lead, title) for title in (title_a, title_b))
    if lead_a and lead_b and lead_a[1].casefold() != lead_b[1].casefold() and not codes_a & codes_b:
        return False
    # A single replacement inside an otherwise identical title can be the
    # candidate, counterparty or product that distinguishes the stories.
    tokens_a, tokens_b = normalize(title_a).split(), normalize(title_b).split()
    if len(tokens_a) >= 5 and sorted(tokens_a) == sorted(tokens_b):
        return numeric_a == numeric_b and (same_day or elapsed <= timedelta(hours=2))
    if (published_a - timedelta(hours=8)).date() == (published_b - timedelta(hours=8)).date():
        if same_quantified_gap(title_a, title_b, codes_a, codes_b, numeric_a, numeric_b):
            return True
    if not same_day:
        return False
    edits = [op for op in SequenceMatcher(None, tokens_a, tokens_b, autojunk=False).get_opcodes()
             if op[0] != "equal"]
    if len(edits) == 1:
        op, i, end_i, j, end_j = edits[0]
        if op == "replace" and i > 0 and end_i < len(tokens_a) and end_i-i == end_j-j == 1:
            if re.fullmatch(r"[가-힣]{2,5}", tokens_a[i]) and re.fullmatch(r"[가-힣]{2,5}", tokens_b[j]):
                return False
    if same_subject_with_shared_count(title_a, title_b, numeric_a, numeric_b):
        return True
    numeric_compatible = numeric_a == numeric_b or (
        numeric_a and numeric_b and (numeric_a <= numeric_b or numeric_b <= numeric_a)
    )
    if not numeric_compatible:
        return False
    # A quoted name and matching action can survive a wholly rewritten lead.
    quoted_action = r"[‘“'\"]([^’”'\"]+)[’”'\"]\s*(?:이달\s*)?(분양\s*예정)"
    project_a, project_b = (re.search(quoted_action, title) for title in (title_a, title_b))
    if project_a and project_b:
        name_a, name_b = (title_characters(project[1]) for project in (project_a, project_b))
        if len(name_a) >= 8 and name_a == name_b:
            return True
    if title_character_overlap(title_characters(title_a), title_characters(title_b)):
        return True
    if numeric_a != numeric_b:
        return False
    ta, tb = words(title_a), words(title_b)
    common = ta & tb
    if len(common) < 5:
        return False
    # Attribute the same verbatim action to the same officeholder even when
    # different outlets paraphrase the surrounding quote.
    speaker = r"^([가-힣]{1,3})\s*(대통령|총리)"
    left = re.match(speaker, title_a.replace("李", "이").replace("韓", "한"))
    right = re.match(speaker, title_b.replace("李", "이").replace("韓", "한"))
    if left and right and left.groups() == right.groups():
        tail_a = re.split(r"…|\.{2,}", title_a)[-1]
        tail_b = re.split(r"…|\.{2,}", title_b)[-1]
        if len(tokens(tail_a)) >= 3 and normalize(tail_a) == normalize(tail_b):
            return True
    # Several distinct titles share a company and an action. Require almost
    # the entire headline to agree before treating a rewrite as the same event.
    return len(common) / len(ta | tb) >= 0.8 and max(len(ta-tb), len(tb-ta)) <= 1 and (ta <= tb or tb <= ta)


def similar(a,b):
    if abs((clock(a)-clock(b)).total_seconds())>48*3600:
        return False
    market_a, market_b = us_market_move(a), us_market_move(b)
    if market_a or market_b:
        if not market_a or not market_b or not market_a[0] or market_a[0] != market_b[0]:
            return False
        if market_a[1] is not None and market_b[1] is not None:
            direction_a, rate_a = market_a[1]
            direction_b, rate_b = market_b[1]
            coarse, precise = sorted((rate_a, rate_b), key=lambda rate: -rate.as_tuple().exponent)
            # Match 2.3 with 2.31 while keeping conflicting hundredths apart.
            return direction_a == direction_b and (
                coarse == precise or (
                    coarse.as_tuple().exponent == -1 and precise.as_tuple().exponent == -2
                    and precise.quantize(coarse, rounding=ROUND_HALF_UP) == coarse
                )
            )
        return market_a == market_b and a["title"] == b["title"]
    if compatible_contract(a,b):
        return True
    pa,pb=privacy_incident(a["title"]),privacy_incident(b["title"])
    if pa and pb and clock(a).date()==clock(b).date() and pa[0]==pb[0]:
        return pa[1] is None or pb[1] is None or pa[1]==pb[1]
    title_a, title_b = editorial_title(a), editorial_title(b)
    if title_a != title_b and normalize(title_a) == normalize(title_b):
        if headline_numbers(title_a) == headline_numbers(title_b) and stage(title_a) == stage(title_b):
            return True
    if a["press"] == b["press"] and title_a == title_b:
        return True
    if same_day_editorial(a,b):
        return True
    if signature(a["title"]) != signature(b["title"]) or stage(a["title"]) != stage(b["title"]):
        return False
    if normalize(a["title"]) == normalize(b["title"]):
        return True
    ta,tb = tokens(a["title"]),tokens(b["title"])
    common = ta & tb
    ea,eb = set(a["event_types"]),set(b["event_types"])
    # Conflicting or unknown event types must not be silently merged.
    if not ea or ea != eb or len(common)<4:
        return False
    if {x for x in ta if any(c.isdigit() for c in x)} != {x for x in tb if any(c.isdigit() for c in x)}:
        return False
    ca,cb = {s[1] for s in a["stocks"]},{s[1] for s in b["stocks"]}
    return (not ca or not cb or bool(ca & cb)) and len(common)/len(ta|tb)>=0.72

def stock_evidence(articles):
    links={}
    for a in articles:
        # DART adapter supplies the filing issuer's stock code. This is not proof of benefit.
        u=urlsplit(a["url"])
        is_filing=(a.get("source_kind")=="official_disclosure" and a.get("source_feed")=="DART"
                   and u.scheme=="https" and u.hostname=="dart.fss.or.kr"
                   and u.path=="/dsaf001/main.do"
                   and bool(re.fullmatch(r"\d{14}",dict(parse_qsl(u.query)).get("rcpNo",""))))
        for name,code in a["stocks"]:
            row=links.setdefault(code,{"code":code,"name":name,"relation":"title_mention_unverified","evidence":[]})
            relation="official_filing_issuer" if is_filing else "title_mention_unverified"
            if is_filing:
                row["name"]=name
                row["relation"]=relation
            row["evidence"].append({"url":a["url"],"relation":relation})
    return [links[c] for c in sorted(links)]

def build(rows):
    prepared = [a for row in rows if isinstance(row,dict) if (a:=prepare(row))]
    prepared.sort(key=lambda a:(-a["score"],-clock(a).timestamp(),a["url"]))
    groups, by_url, index = [], {}, defaultdict(set)
    contract_index=defaultdict(set)
    title_index=defaultdict(set)
    phrase_index=defaultdict(set)
    for a in prepared:
        if a["url"] in by_url:
            continue
        ts = tokens(a["title"])
        candidates = set().union(*(index[t] for t in ts)) if ts else set()
        title = editorial_title(a)
        letters = title_characters(title)
        phrases = {letters[i:i+8] for i in range(len(letters) - 7)}
        for phrase in phrases:
            candidates.update(phrase_index.get(phrase, ()))
        title_key=normalize(title)
        if title_key:candidates.update(title_index[title_key])
        key=contract_identity(a)
        if key:candidates.update(contract_index[key])
        # Complete-link comparison prevents a bridge headline from joining incompatible contracts.
        g = next((i for i in sorted(candidates) if all(similar(a,x) for x in groups[i])),None)
        if g is None:
            g = len(groups)
            groups.append([])
        groups[g].append(a)
        by_url[a["url"]] = g
        if key:contract_index[key].add(g)
        if title_key:title_index[title_key].add(g)
        for phrase in phrases:
            phrase_index[phrase].add(g)
        for t in ts:
            index[t].add(g)
    result=[]
    for articles in groups:
        lead=articles[0]
        stocks=stock_evidence(articles)
        result.append({"id":hashlib.sha256(lead["url"].encode()).hexdigest()[:20],
                       "headline":lead["title"],"category":lead["category"],
                       "keyword_score":lead["score"],"article_count":len(articles),
                       "source_count":len({a["press"] for a in articles}),
                       "stocks":stocks,
                       "themes":sorted({t for a in articles for t in a["themes"]}),
                       "articles":articles,"status":"candidate_not_verified"})
    return {"schema":1,"method":"conservative_title_clustering_v5_shared_title_text",
            "input_count":len(rows),"accepted_count":len(prepared),
            "unique_url_count":len(by_url),"event_count":len(result),
            "missing_published_at":sum(a["published_at"] is None for a in prepared),
            "events":result}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    rows=json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(rows,list):
        p.error("Expected a list of feed articles")
    output=build(rows)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    temp=args.output.with_suffix(".tmp")
    temp.write_text(json.dumps(output,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    temp.replace(args.output)
    print(json.dumps({k:v for k,v in output.items() if k!="events"},ensure_ascii=False))
if __name__=="__main__":
    main()
