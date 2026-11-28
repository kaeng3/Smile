import unittest
from smile2.material_stage import material_stage,annotate_sections
class MaterialStageTests(unittest.TestCase):
    def event(self,*titles):
        return {"id":"x","articles":[{"title":t,"url":"https://example.org/"+str(i)} for i,t in enumerate(titles)]}
    def keys(self,r):return {x["id"] for x in r["signals"]}
    def test_application_not_approval(self):
        r=material_stage(self.event("신약 허가 신청"))
        self.assertIn("application",self.keys(r))
        self.assertNotIn("approval", self.keys(r))
        self.assertFalse(r["mixed_stage_cues"])
        self.assertEqual(r["status"],"unverified")
    def test_negation_and_risk_retained(self):
        r=material_stage(self.event("인수설 사실무근","계약 체결 후 계약 해지","유상증자 결정"))
        self.assertTrue({"rumor","denial","negative","contract","financing"}<=self.keys(r))
        self.assertTrue(r["review_required"])
    def test_disruption_closure_and_certification_from_reported_headlines(self):
        cases = [
            ("이달 들어 4곳 운항 중단… 고유가에 유럽 항공사 ‘줄도산’ 공포 확산", "disruption", "운항 중단"),
            ("영국 노동연금부, 사이버 공격 감지…서비스 일부 중단", "disruption", "서비스 일부 중단"),
            ("이란 전쟁에 기름값 치솟더니…유럽 항공사들 줄줄이 문 닫는다", "closure", "문 닫는다"),
            ("한화시스템, 나토 품질인증 획득…유럽 수출 속도", "certification", "품질인증 획득"),
        ]
        for title, key, term in cases:
            with self.subTest(title=title):
                event = self.event(title)
                r = material_stage(event)
                expected = {key, "security_incident"} if "사이버 공격" in title else {key}
                self.assertEqual(self.keys(r), expected)
                signal = next(signal for signal in r["signals"] if signal["id"] == key)
                self.assertEqual(signal["evidence"], [
                    {"url": event["articles"][0]["url"], "terms": [term]},
                ])

    def test_operations_do_not_hide_separate_contract_cancellation(self):
        r = material_stage(self.event("운항 중단 이어 공급계약 취소"))
        self.assertEqual(self.keys(r), {"disruption", "negative"})
        self.assertEqual(r["signals"][0]["terms"], ["취소"])

    def test_no_acquisition_or_closure_from_intent_or_support(self):
        r = material_stage(self.event("품질인증 획득 예정", "소상공인 폐업 지원"))
        self.assertEqual(self.keys(r), {"plan"})

    def test_material_context_across_sectors(self):
        cases = [
            ("삼성증권, VOC 해킹으로 총 1만2168명 개인정보 유출", {"security_incident"}),
            ("삼성SDI, ESS 정부계약 63% 수주", {"contract"}),
            ("삼성SDI, ESS 정부계약 수주 기대", set()),
            ("기업용 AI 정식 출시", {"launch"}),
            ("기업용 AI 정식 출시 예정", {"plan"}),
            ("법관대표회의, 탄핵 시도 즉시 중단해야", {"request"}),
            ("노조, 운항 중단 요구", {"request"}),
            ("신약 승인 거부", {"negative"}),
            ("경남제약, 40억원 유상증자…제3자배정", {"financing"}),
            ("삼성SDS, 자사주 2만7614주 소각", {"buyback"}),
            ("기업, 자사주 소각 결정", {"buyback"}),
            ("삼성생명과 신한은행, 양보는 없다", set()),
            ("올 개인정보 유출 신고 1019건, 역대 최다", set()),
        ]
        for title, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(self.keys(material_stage(self.event(title))), expected)

    def test_empty_not_confirmed(self):
        r=material_stage(self.event("기업 소식"))
        self.assertEqual(r["signals"],[])
        self.assertEqual(r["status"],"unverified")
    def test_annotations_preserve_events(self):
        e=self.event("법안 통과 보도")
        a=annotate_sections([{"id":"policy","count":1,"events":[e]}])
        self.assertEqual(a[0]["count"],1)
        self.assertNotIn("material_stage",e)
        self.assertEqual(a[0]["events"][0]["material_stage"]["evidence_type"],"title_only")
if __name__=="__main__":unittest.main()
