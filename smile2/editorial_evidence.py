"""Evidence provenance and review triage, not source truth or investment ranking."""
from urllib.parse import urlsplit,parse_qs
import re
from .official_feeds import FEEDS
from .taxonomy import classify, hits, normalized
from .news_engine import normalize, parse_time
from .material_stage import material_stage

OFFICIAL_HOSTS={name:urlsplit(url).hostname for name,(url,_) in FEEDS.items()}

def official_link(a):
    u=urlsplit(a.get("url") or "")
    if u.scheme!="https" or not u.hostname or u.username or u.password:
        return False
    if a.get("source_kind")=="official_rss":
        return OFFICIAL_HOSTS.get(a.get("source_feed"))==u.hostname
    if a.get("source_kind")=="official_disclosure" and a.get("source_feed")=="DART":
        return (u.hostname=="dart.fss.or.kr" and u.path=="/dsaf001/main.do"
                and bool(re.fullmatch(r"\d{14}",parse_qs(u.query).get("rcpNo",[""])[0])))
    return False

def evidence_review(e):
    articles=e.get("articles",[])
    official=[a["url"] for a in articles if official_link(a)]
    c=e.get("classification") or classify(e["headline"],e.get("category",""))
    m=e.get("material_stage") or material_stage(e)
    keys={s["id"] for s in m["signals"]}
    caution=bool(keys & {"denial","negative","risk","disruption","closure","security_incident"} or m["mixed_stage_cues"])
    material=bool(keys & {"contract","approval","completed","application","clinical","preliminary","rumor","plan","certification","launch","financing","buyback"})
    reasons=[]
    if caution:reasons.append("caution")
    if official:reasons.append("official_link")
    if material:reasons.append("material_cue")
    if c["review_required"]:reasons.append("classification_review")
    if any(not a.get("published_at") for a in articles):reasons.append("publication_unknown")
    # No numerical confidence, impact score or automatic trading instruction.
    return {"schema":1,"status":"unverified","evidence_type":"title_only",
            "official_urls":sorted(set(official)),
            "source_link_count":sum(a.get("link_kind")=="source_url" for a in articles),
            "portal_link_count":sum(a.get("link_kind")=="portal" for a in articles),
            "aggregator_link_count":sum(a.get("link_kind")=="aggregator" for a in articles),
            "publisher_count":len({a.get("press") for a in articles if a.get("press")}),
            "independent_confirmation":"not_assessed","body_checked":False,
            "review_reasons":reasons,
            "note":"Official link origin is checked against configured source metadata, not article content. Publisher counts do not establish independence."}

TITLE_THEMES = {
    "AI": ("ai", "인공지능", "생성형 ai", "llm", "챗봇"),
    "로봇": ("로봇", "휴머노이드"),
    "반도체": ("반도체", "hbm", "dram", "낸드", "파운드리", "웨이퍼", "ai칩", "gpu"),
    "디스플레이": ("디스플레이", "oled"),
    "이차전지": ("이차전지", "2차전지", "배터리", "전고체", "양극재", "음극재"),
    "에너지저장장치": ("에너지저장장치", "에너지 저장 장치", "ess"),
    "자동차": ("자동차", "전기차", "자율주행", "완성차"),
    "전력·원전": ("전력망", "변압기", "원전", "원자력발전"),
    "재생에너지": ("태양광", "해상풍력", "재생에너지"),
    "조선·해운": ("조선업", "조선소", "해운", "컨테이너선"),
    "바이오·의료": ("신약", "항암", "치료제", "의료기기", "백신", "바이오"),
    "가상자산": ("비트코인", "이더리움", "가상자산", "암호화폐"),
    "스테이블코인": ("스테이블코인",),
    "토큰증권": ("토큰증권", "sto"),
    "사이버보안": ("사이버보안", "사이버 공격", "해킹", "개인정보 유출", "고객정보 유출", "회원정보 유출"),
    "항공 운송": ("항공사", "운항 중단", "항공편", "저비용항공", "lcc"),
    "유가·원유": ("고유가", "국제유가", "국제 유가", "원유", "기름값"),
    "금리·통화정책": ("기준금리", "금리 인상", "금리 인하", "통화정책"),
    "건설·부동산": ("재개발", "재건축", "아파트 분양", "분양 예정", "주택시장", "부동산"),
    "소비·유통": ("화장품", "면세점", "백화점", "편의점", "홈쇼핑"),
    "우주·항공": ("인공위성", "우주항공", "스페이스x", "우주발사체", "항공기"),
    "국방·방산": ("국방", "방산", "전투기", "군수지원선"),
}


def title_theme_evidence(articles):
    themes = {}
    for article in articles:
        title = normalized(article.get("title") or "")
        for label, terms in TITLE_THEMES.items():
            matches = hits(title, terms)
            if matches:
                themes.setdefault(label, []).append({"terms": matches, "url": article["url"]})
    return [{"label": label, "sources": sources} for label, sources in sorted(themes.items())]


def annotate_event(e):
    return {**e,"evidence_review":evidence_review(e),
            "theme_evidence":title_theme_evidence(e.get("articles", []))}

def annotate_sections(sections):
    return [{**s,"events":[annotate_event(e) for e in s["events"]]} for s in sections]

def premarket_signals(sections):
    """Editorial shortlist from observable source and timing signals."""
    eligible=[]
    for section in sections:
        for event in section["events"]:
            coverage={}
            titles=set()
            articles=event.get("articles",[])
            times=[stamp for article in articles if (stamp:=parse_time(article.get("published_at")))]
            if not times:
                continue
            first=min(times)
            official=any(official_link(article) for article in articles)
            for article in sorted(articles,key=lambda item:item.get("published_at") or ""):
                stamp=parse_time(article.get("published_at"))
                if not stamp or (stamp-first).total_seconds()>3600 or article.get("link_kind")!="source_url":
                    continue
                publisher=normalize(article.get("press"))
                host=urlsplit(article.get("url") or "").hostname
                title=normalize(article.get("title"))
                if not publisher or not host or not title or title in titles:
                    continue
                if publisher in coverage or host in coverage.values():
                    continue
                coverage[publisher]=host
                titles.add(title)
            # Keep material single-source candidates, explicitly unverified.
            material="material_cue" in event.get("evidence_review",{}).get("review_reasons",[])
            confirmed_signal=official or len(coverage)>=2
            if not confirmed_signal and not (material and coverage):
                continue
            evidence={"official":official,"sources_in_first_hour":len(coverage),
                      "single_source_candidate":not confirmed_signal}
            key=(-int(official),-int(confirmed_signal),-len(coverage),-event.get("keyword_score",0),-first.timestamp(),event["id"])
            eligible.append((key,section["id"],{**event,"premarket_signal":evidence}))
    picked={section["id"]:[] for section in sections}
    for _, category, event in sorted(eligible,key=lambda candidate:candidate[0]):
        if len(picked[category])<7:
            picked[category].append(event)
    return [{**section,"events":picked[section["id"]],"count":len(picked[section["id"]])}
            for section in sections]
