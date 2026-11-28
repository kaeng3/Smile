import unittest
from smile2.material_stage import material_stage
from smile2.editorial_evidence import evidence_review,official_link,annotate_sections,annotate_event
class EditorialEvidenceTests(unittest.TestCase):
    def article(self,**kw):
        return {"url":"https://example.org/a","title":"기업 계약 체결","press":"test","link_kind":"source_url",**kw}
    def test_official_origin_not_publisher_name(self):
        a=self.article()
        a.update(source_kind="official_rss",source_feed="한국은행 통화정책",url="https://www.bok.or.kr/portal/example")
        self.assertTrue(official_link(a))
        self.assertFalse(official_link({**a,"url":"https://www.bok.or.kr.example.org/a"}))
        self.assertFalse(official_link({**a,"source_kind":"news_metadata"}))
        self.assertFalse(official_link({**a,"url":"http://www.bok.or.kr/a"}))
    def test_dart_exact_origin(self):
        a={"source_kind":"official_disclosure","source_feed":"DART","url":"https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261127000001"}
        self.assertTrue(official_link(a))
        self.assertFalse(official_link({**a,"url":"https://dart.fss.or.kr/dsaf001/main.do?rcpNo=abc"}))
    def test_conflicting_cues_not_confirmation(self):
        a=self.article();a["title"]="기업 계약 체결 후 계약 해지"
        e={"id":"x","headline":a["title"],"articles":[a,{**a,"url":"https://example.org/b","press":"other"}]}
        r=evidence_review(e)
        self.assertIn("caution",r["review_reasons"])
        self.assertEqual(r["publisher_count"],2)
        self.assertEqual(r["independent_confirmation"],"not_assessed")
        self.assertFalse(r["body_checked"])
        self.assertEqual(r["official_urls"],[])
        s=annotate_sections([{"id":"corp","count":1,"events":[e]}])
        self.assertEqual(s[0]["events"][0]["id"],"x")
        self.assertNotIn("evidence_review",e)
    def test_editorial_themes_require_direct_title_terms(self):
        for title, legacy in [
            ("[법안 톺아보기] 차별금지법 대신 평등법 꺼낸 與…20년 만에 국회 문턱 넘나", ["2차전지", "반도체", "이재명"]),
            ("산업부 장관, 노동특례는 첨단산업 연구개발 한정", ["항암", "2차전지", "원전"]),
            ("중소상공인협회, 규제 입법 멈추고 금융·폐업 지원을", ["스테이블코인", "가상자산", "자동차"]),
        ]:
            with self.subTest(title=title):
                a = {**self.article(), "title": title}
                e = annotate_event({"headline": title, "articles": [a], "themes": legacy})
                self.assertEqual(e["theme_evidence"], [])

    def test_grouped_theme_uses_only_headlines_with_evidence(self):
        lead = {**self.article(), "title": "AI 안경 다음은 AI 렌즈? 규제 논의", "themes": ["AI", "반도체", "자동차"]}
        other = {**self.article(), "url": "https://example.org/b", "title": "AI 안경에 HBM 반도체 활용 논의"}
        e = annotate_event({"headline": lead["title"], "articles": [lead, other]})
        themes = {item["label"]: item["sources"] for item in e["theme_evidence"]}
        self.assertEqual(set(themes), {"AI", "반도체"})
        self.assertEqual(themes["반도체"], [{"terms": ["반도체", "hbm"], "url": other["url"]}])
        self.assertEqual({source["url"] for source in themes["AI"]}, {lead["url"], other["url"]})
        self.assertEqual(e["articles"], [lead, other])

    def test_themes_describe_subject_and_material_describes_what_happened(self):
        events = [
            ("삼성SDI, ESS 정부계약 63% 수주", "contract", {"에너지저장장치"}),
            ("삼성증권, 해킹으로 개인정보 유출", "security_incident", {"사이버보안"}),
            ("유럽 항공사, 고유가에 운항 중단", "disruption", {"항공 운송", "유가·원유"}),
            ("경남제약, 40억원 유상증자", "financing", set()),
        ]
        for headline, material, themes in events:
            with self.subTest(headline=headline):
                article = {**self.article(), "title": headline}
                e = annotate_event({"headline": headline, "articles": [article]})
                self.assertIn(material, {signal["id"] for signal in material_stage(e)["signals"]})
                self.assertEqual({theme["label"] for theme in e["theme_evidence"]}, themes)
                self.assertEqual({source["url"] for theme in e["theme_evidence"] for source in theme["sources"]},
                                 {article["url"]} if themes else set())

if __name__=="__main__":unittest.main()
