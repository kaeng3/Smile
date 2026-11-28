"""Explicit title cues for editorial review, never verified event states or trade signals."""
import re
from .taxonomy import normalized,hits
RULES=(
 ("rumor","설·미확정 보도",("인수설","매각설","투자설","수주설","가능성","관측","소문","미확정","확정되지")),
 ("denial","부인·해명",("사실무근","부인","해명","오보")),
 ("negative","철회·취소·중단",("철회","취소","계약 해지","계약해지","해지","중단","반려","불허","미승인","승인 거부")),
 ("disruption","운항·서비스 차질",()),
 ("closure","폐업·영업 종료 단서",()),
 ("certification","인증 획득 표현",()),
 ("security_incident","보안 사고·정보 유출 단서",()),
 ("launch","제품·서비스 출시 표현",()),
 ("financing","자금 조달 단서",("유상증자","회사채 발행","자금 조달")),
 ("buyback","자사주 매입·소각 단서",("자사주 매입","자사주 매수","자사주 소각")),
 ("request","요구·촉구 표현",()),
 ("plan","검토·계획",("검토","추진","계획","예정","협상","논의","목표","전망")),
 ("application","신청·접수",("신청","접수","제출")),
 ("preliminary","잠정·추정",("잠정","추정","예비","전망치")),
 ("contract","계약 체결 표현",("공급계약 체결","계약 체결","계약체결","수주 확정","본계약 체결")),
 ("approval","승인·허가 표현",("승인","허가","법안 통과","법안 가결","허가 획득")),
 ("completed","완료·시행 표현",("완료","시행","집행","인수 완료","상용화")),
 ("clinical","임상 진행 단서",("임상","임상시험","임상 결과","임상 진입")),
 ("risk","위험·악재 검토 단서",("적자전환","적자 확대","실적 악화","상장폐지","횡령","배임","리콜","과징금","거래정지")),
)
# Keep interruptions to operations separate from withdrawals of projects or contracts.
DISRUPTION = re.compile(r"(?:운항|운행|운영|서비스|가동|생산|영업)\s*(?:(?:일부|전면|일시|잠정)\s*)?(?:중단|정지|취소|차질)")
CLOSURE = re.compile(r"폐업|영업\s*종료|문\s*닫(?:는다|았다|는|았던)")
SECURITY_INCIDENT = re.compile(
    r"(?:개인\s*정보|고객\s*정보|회원\s*정보|소스코드)\s*(?:(?:일부|추가)\s*)?유출|해킹|사이버\s*공격"
)
LAUNCH = re.compile(r"정식\s*출시|(?:제품|서비스|신제품|신차|스토리지)\s*출시")
CERTIFICATION = re.compile(r"(?:품질\s*)?인증\s*(?:을\s*)?(?:획득|취득|통과|받아|받았다)")


def title_signals(title):
    text = normalized(title)
    requested = re.findall(r"(?:철회|취소|중단)\s*(?:해야|하라|(?:을|를)?\s*(?:요구|촉구))", text)
    operations = text
    for phrase in requested:
        operations = operations.replace(phrase, " ")
    disruptions = DISRUPTION.findall(operations)
    closure = CLOSURE.findall(text)
    if re.search(r"폐업\s*(?:지원|신청|상담)|문\s*닫[^…]{0,8}(?:위기|우려|가능성)|문\s*닫(?:는|았)[^…]{0,8}(?:시간|시각)", text):
        closure = []
    closure = [term for term in closure if not term.startswith("문") or
               re.search(r"항공사|회사|업체|기업|가게|점포|매장|공장|식당", text)]
    certifications = CERTIFICATION.findall(text)
    if re.search(r"인증\s*(?:을\s*)?(?:획득|취득|통과)\s*(?:실패|신청|예정|목표|추진|검토)", text):
        certifications = []
    security = SECURITY_INCIDENT.findall(text)
    if re.search(r"유출\s*신고\s*\d|사이버\s*공격\s*(?:훈련|대비|예방)|해킹\s*(?:훈련|대비|예방)", text):
        security = []
    launch = LAUNCH.findall(text)
    if re.search(r"출시\s*(?:예정|계획|준비|추진|이후|기대|연기|취소)", text):
        launch = []
    contextual = {
        "request": requested,
        "disruption": disruptions,
        "closure": closure,
        "certification": certifications,
        "security_incident": security,
        "launch": launch,
    }
    for key, _, words in RULES:
        if key in contextual:
            yield key, contextual[key]
        else:
            source = text
            if key == "negative":
                source = DISRUPTION.sub(" ", source)
                for phrase in requested:
                    source = source.replace(phrase, " ")
            if key == "approval":
                source = re.sub(r"(?:승인|허가)\s*(?=신청|심사|검토|예정|거부|반려)", " ", source)
                source = re.sub(r"(?:미승인|불허)", " ", source)
            terms = hits(source, words)
            if key == "buyback":
                quantified = re.search(r"자사주\s*[\d,만천]+\s*주\s*(?:매입|매수|소각)", source)
                if quantified:
                    terms = sorted(set(terms) | {quantified[0]})
            if key == "contract" and re.search(r"수주", source) and not re.search(
                r"수주\s*(?:설|가능성|기대|목표|추진|경쟁|전망|예정|계획|잔고|실적|공시\s*예정)", source
            ):
                terms = sorted(set(terms) | {"수주"})
            yield key, terms



def material_stage(e):
    # Inspect each original title; contradictory terms across titles must be retained.
    by_signal = {}
    for article in e.get("articles", []):
        for key, terms in title_signals(article["title"]):
            if terms:
                by_signal.setdefault(key, []).append({"url": article["url"], "terms": terms})
    signals = [
        {"id": key, "label": label, "terms": sorted({word for row in by_signal[key] for word in row["terms"]}),
         "evidence": by_signal[key]}
        for key, label, _ in RULES if key in by_signal
    ]
    keys={s["id"] for s in signals}
    conflict=bool(keys & {"rumor","denial","negative","plan","application","preliminary","request"} and keys & {"contract","approval","completed","certification","launch"})
    return {"schema":1,"evidence_type":"title_only","status":"unverified","signals":signals,
            "review_required":bool(conflict or keys & {"rumor","denial","negative","risk","disruption","closure","security_incident"}),
            "mixed_stage_cues":conflict,"note":"Headline terms may be negated, quoted or historical. No event status, direction, price causation or trade signal established."}
def annotate_sections(sections):
    return [{**s,"events":[{**e,"material_stage":material_stage(e)} for e in s["events"]]} for s in sections]
