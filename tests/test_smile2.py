import unittest
from smile2.news_engine import build, canonical_url, parse_time
from smile2.audit_history import audit

def row(title,url,**kwargs):
    return dict(title=title,url=url,seen="2026-11-26 18:00",press="source",score=10,**kwargs)

class NewsTests(unittest.TestCase):
    def test_us_market_recap_preserves_each_source_and_separate_stock(self):
        from smile2.taxonomy import group

        reports = [
            ("이투데이", "05:59", "[속보] 뉴욕증시, AIㆍ반도체주 반등에 상승 마감⋯나스닥 2.3%↑"),
            ("여성신문", "06:47", "뉴욕증시, AI·기술주 반등에 일제히 상승…나스닥 2.3%↑"),
            ("KBS", "04:10", "뉴욕증시, 반도체주 반등에 일제히 상승…나스닥 2.3%↑"),
            ("한국경제", "07:11", "AI 투자 우려 속 기술주 반등…나스닥 2.3% 상승 [뉴욕증시]"),
            ("MBC", "05:41", "뉴욕증시, AI·기술주 반등에 일제히 상승 마감‥나스닥 2.3%↑"),
        ]
        rows = [
            dict(row(title, f"https://example.org/{i}", published_at=f"2026-11-28T{time}:00+09:00"), press=press)
            for i, (press, time, title) in enumerate(reports)
        ]
        stock = row("한국서 5% 뛴 SK하이닉스, 미국선 7%대 급등…나스닥도 2.31%↑",
                    "https://example.org/stock", published_at="2026-11-28T06:58:00+09:00",
                    stocks=[["SK하이닉스", "000660"]])
        result = build(rows + [stock])
        self.assertEqual(result["event_count"], 2)
        recap, individual = sorted(result["events"], key=lambda event: -event["article_count"])
        self.assertEqual(recap["source_count"], 5)
        self.assertEqual({a["url"] for a in recap["articles"]}, {r["url"] for r in rows})
        self.assertEqual([a["url"] for a in individual["articles"]], [stock["url"]])
        sections = group(result["events"])
        self.assertEqual(len(sections), 26)
        economy = next(section for section in sections if section["id"] == "economy")
        self.assertIn(recap["id"], {event["id"] for event in economy["events"]})

    def test_us_market_recap_requires_compatible_market_session_direction_and_rate(self):
        title = "뉴욕증시, AI·기술주 반등…나스닥 2.3%↑"
        base = row(title, "https://example.org/base", published_at="2026-11-28T04:10:00+09:00")
        for other, published in [
            (title, "2026-11-27T04:10:00+09:00"),
            (title, None),
            (title.replace("2.3%↑", "2.3%↓"), base["published_at"]),
            (title.replace("2.3%", "2.4%"), base["published_at"]),
            (title.replace("뉴욕증시", "일본증시"), base["published_at"]),
            (title.replace("반등", "장중 반등"), base["published_at"]),
            (title.replace("반등", "시간외 반등"), base["published_at"]),
            (title.replace("AI·기술주 반등", "SK하이닉스 5% 반등"), base["published_at"]),
        ]:
            with self.subTest(title=other, published=published):
                self.assertEqual(build([base, row(other, "https://example.org/other",
                                                published_at=published)])["event_count"], 2)

    def test_us_market_rounded_rate_cannot_bridge_conflicting_precise_rates(self):
        rows = [
            row(f"뉴욕증시, 기술주 반등…나스닥 {rate}% 올라", f"https://example.org/{rate}",
                published_at=published, cat="증시")
            for rate, published in [
                ("2.3", "2026-11-27T23:55:00+09:00"),
                ("2.31", "2026-11-28T04:10:00+09:00"),
                ("2.34", "2026-11-28T04:10:00+09:00"),
            ]
        ]
        self.assertEqual(build(rows[:2])["event_count"], 1)
        self.assertEqual(build(rows)["event_count"], 2)

    def test_cross_category_editorial_rewrites_preserve_all_links(self):
        from smile2.taxonomy import group

        families = [
            ("politics", [
                "조희대 탄핵 추진에 세계변호사협회도 우려…재검토 촉구",
                "세계변호사협회, 조희대 대법원장 탄핵 추진 우려…판결 불만으로 탄핵 안 돼",
            ]),
            ("politics", [
                "李 대통령 “자본시장 정상화가 정부 핵심 과제…자본시장대전환위원장에 전권 부여”",
                "이 대통령 \"자본시장 정상화, 핵심 국정과제…자본시장대전환위원장에 전권 부여\"",
            ]),
            ("corp", [
                "SK하이닉스, 주가 하락에 적극 대응…자사주 매입 주문량 2배 확대",
                "SK하이닉스, 자사주 일일 매수 주문량 두 배로…주주가치 제고",
            ]),
            ("finance", [
                "iM금융지주, 차기 회장 후보군 황병우 등 3명 압축",
                "iM금융지주, 차기 회장 후보군 황병우 등 3명으로 압축",
            ]),
            ("other", [
                "'SM 시세조종 혐의' 카카오 김범수 무죄 확정…공소청 상고 포기",
                "김범수 카카오, SM엔터 시세조종 혐의 무죄 확정…공소청 상고 포기",
            ]),
        ]
        for category, titles in families:
            with self.subTest(titles=titles):
                rows = [row(title, f"https://example.org/{i}", published_at="2026-11-28T06:00:00+09:00")
                        for i, title in enumerate(titles)]
                sections = group(build(rows)["events"])
                self.assertEqual(len(sections), 26)
                events = [event for section in sections for event in section["events"]]
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["classification"]["category_id"], category)
                self.assertEqual({a["url"] for a in events[0]["articles"]}, {r["url"] for r in rows})

    def test_cross_category_editorial_preserves_distinct_events(self):
        pairs = [
            ("세계변호사협회, 조희대 대법원장 탄핵 우려", "세계변호사협회, 김명수 대법원장 탄핵 우려"),
            ("세계변호사협회, 조희대 대법원장 탄핵 우려", "세계변호사협회, 조희대 대법원장 탄핵 우려 입장 철회"),
            ("SK하이닉스, 자사주 매입 주문량 2배 확대", "SK하이닉스, 자사주 매입 주문량 3배 확대"),
            ("SK하이닉스, 자사주 매입 주문량 2배 확대", "삼성전자, 자사주 매입 주문량 2배 확대"),
            ("SK하이닉스, 자사주 매입 주문량 2배 확대", "SK하이닉스, 자사주 매입 주문량 2배 확대 계획 취소"),
            ("iM금융지주, 차기 회장 후보군 황병우 등 3명 압축", "iM금융지주, 차기 회장 후보군 이성호 등 3명 압축"),
            ("카카오 김범수 시세조종 혐의 무죄 확정", "카카오 김범수 시세조종 혐의 유죄 확정"),
            ("기업 매출 20%↑", "기업 매출 20%↓"),
        ]
        for titles in pairs:
            with self.subTest(titles=titles):
                rows = [row(title, f"https://example.org/{i}", published_at="2026-11-28T06:00:00+09:00")
                        for i, title in enumerate(titles)]
                self.assertEqual(build(rows)["event_count"], 2)

    def test_publisher_suffix_keeps_direct_and_aggregated_urls(self):
        title = "뉴욕증시 반등…엔비디아 공시 발표"
        rows = [
            dict(row(title, "https://example.org/1"), press="머니투데이"),
            dict(row(title + " - 머니투데이", "https://news.google.com/rss/2"), press="머니투데이"),
        ]
        result = build(rows)
        self.assertEqual(result["event_count"], 1)
        self.assertEqual({a["url"] for a in result["events"][0]["articles"]}, {r["url"] for r in rows})

    def test_shared_title_text_clusters_samsung_securities_reports(self):
        from smile2.taxonomy import group

        titles = [
            "삼성증권, 개인정보 유출 3927명 추가 확인… 피해 고객 1.2만명",
            "삼성증권, 개인정보 유출 3927명 추가 확인…해킹 피해 1만2000명 넘어",
            "삼성증권, 고객정보 유출 3천927명 추가 확인…총 1만2천168명",
            "삼성증권, VOC 해킹으로 총 1만2168명 개인정보 유출",
            "삼성증권 고객정보 유출 총 1만 2168명…정밀검증 후 추가 확인",
            "삼성증권, 고객정보 유출 3927명 추가 확인…총 1만2168명",
            "'해킹 피해' 삼성증권, 추가 정보유출 확인…총 1만2168명",
        ]
        reports = [
            row(title, f"https://example.org/{i}", cat=category, published_at="2026-11-27T17:00:00+09:00")
            for i, (title, category) in enumerate(zip(titles, ["기술", "금융", "기타", "기술", "기타", "주요공시", "기술"]))
        ]
        variants = [
            ("삼성증권, VOC 해킹으로 총 8241명 개인정보 유출", "2026-11-27T17:00:00+09:00"),
            ("미래증권, VOC 해킹으로 총 1만2168명 개인정보 유출", "2026-11-27T17:00:00+09:00"),
            ("삼성증권, VOC 해킹으로 총 1만2168명 개인정보 유출 손해배상", "2026-11-27T17:00:00+09:00"),
            ("삼성증권, VOC 해킹으로 총 1만2168명 개인정보 유출 확인", "2026-11-28T17:00:00+09:00"),
        ]
        for title, day in variants:
            with self.subTest(title=title, day=day):
                other = row(title, "https://example.org/other", published_at=day)
                events = build(reports + [other])["events"]
                self.assertEqual(sorted(e["article_count"] for e in events), [1, 7])
                sections = group(events)
                tech = next(section for section in sections if section["id"] == "tech")
                merged = next(e for e in tech["events"] if e["article_count"] == len(reports))
                self.assertEqual({a["url"] for a in merged["articles"]}, {r["url"] for r in reports})

    def test_shared_title_characters_work_when_words_have_different_spacing(self):
        titles = [
            "한빛시, 공공 어린이 재활센터 착공식 개최…주민 참석",
            "한빛시, 공공어린이재활센터 착공식 개최",
            "다온시, 공공 어린이 재활센터 착공식 개최…주민 참석",
        ]
        rows = [
            row(title, f"https://example.org/{i}", published_at="2026-11-27T17:00:00+09:00")
            for i, title in enumerate(titles)
        ]
        self.assertEqual(sorted(e["article_count"] for e in build(rows)["events"]), [1, 2])

    def test_reordered_market_and_scheduled_property_headlines(self):
        for first, duplicate, distinct in [
            ("뉴욕증시, AI 관련주 반등에 상승 출발",
             "AI 관련주 반등에…뉴욕증시 상승 출발",
             "AI 관련주 반등에…뉴욕증시 상승 마감"),
            ("DL이앤씨, 부산 ‘e편한세상 센텀 리버루체’ 이달 분양 예정",
             "DL이앤씨, 부산서 'e편한세상 센텀 리버루체' 분양 예고",
             "DL이앤씨, 부산서 'e편한세상 센텀 리버루체' 분양 취소"),
            ("[표] 거래소 기관 순매수도 상위종목(27일)",
             "[표] 거래소 기관 순매수도 상위종목 (27일)",
             "[표] 거래소 외국인 순매수도 상위종목(27일)"),
        ]:
            with self.subTest(title=first):
                times = ["2026-11-27T17:00:00+09:00"] * 3
                if "뉴욕증시" in first:
                    times = ["2026-11-27T23:43:00+09:00", "2026-11-28T00:04:00+09:00",
                             "2026-11-28T00:10:00+09:00"]
                rows = [row(title, f"https://example.org/{i}", published_at=published)
                        for i, (title, published) in enumerate(zip((first, duplicate, distinct), times))]
                self.assertEqual(sorted(e["article_count"] for e in build(rows)["events"]), [1, 2])

    def test_same_property_name_and_sale_stage_match_different_leads(self):
        titles = [
            "DL이앤씨, 부산 ‘e편한세상 센텀 리버루체’ 이달 분양 예정",
            "센텀·동래 생활권 품었다…'e편한세상 센텀 리버루체' 분양 예정",
        ]
        rows = [row(title, f"https://example.org/{i}", published_at="2026-11-27T17:00:00+09:00")
                for i, title in enumerate(titles)]
        self.assertEqual(build(rows)["event_count"], 1)

    def test_quantified_target_rewrites_cross_midnight_without_merging_other_targets(self):
        titles = [
            ("장재훈 현대차그룹 부회장 “中 업체와 원가 30% 격차…3년 내 최대한 좁힐 것”", "27T17:17"),
            ("[中광저우모터쇼] 장재훈 현대차그룹 부회장 “3년내 중국車업체와 원가 격차 줄일 것”", "27T15:44"),
            ("장재훈 현대차 부회장 “중국과 원가 30% 차이…3년 내 최대한 좁힐 것”", "28T00:34"),
            ("현대차그룹 부회장 “중국과 원가 30% 차이…3년내 격차 줄일 것”", "27T15:38"),
            ("현대차그룹 부회장 “미국과 원가 30% 차이…3년내 격차 줄일 것”", "27T15:38"),
            ("현대차그룹 부회장 “중국과 원가 40% 차이…3년내 격차 줄일 것”", "27T15:38"),
        ]
        rows = [row(title, f"https://example.org/{i}", published_at=f"2026-11-{time}:00+09:00",
                    stocks=[["현대차", "005380"]]) for i, (title, time) in enumerate(titles)]
        events = build(rows)["events"]
        self.assertEqual(sorted(e["article_count"] for e in events), [1, 1, 4])
        event = next(e for e in events if e["article_count"] == 4)
        self.assertEqual({a["url"] for a in event["articles"]}, {r["url"] for r in rows[:4]})

    def test_url_dedup(self):
        r=build([row("기업 수주", "https://example.org/a?utm_source=x"),row("기업 수주","https://example.org/a")])
        self.assertEqual(r["unique_url_count"],1)
    def test_exact_title_multiple_sources(self):
        r=build([row("기업 공급계약 체결","https://a.example/1"),row("[속보] 기업 공급계약 체결","https://b.example/2")])
        self.assertEqual(r["event_count"],1)
        self.assertEqual(r["events"][0]["article_count"],2)
    def test_different_event_stage(self):
        r=build([row("우주 기업 대형 위성 승인 신청","https://a.example/1"),row("우주 기업 대형 위성 승인","https://b.example/2")])
        self.assertEqual(r["event_count"],2)
    def test_unknown_publication(self):
        r=build([row("기업 수주","https://example.org/a")])
        self.assertEqual(r["missing_published_at"],1)
        self.assertIsNone(r["events"][0]["articles"][0]["published_at"])
    def test_timezone(self):
        self.assertEqual(parse_time("2026-11-25T18:30:00Z").isoformat(),"2026-11-26T03:30:00+09:00")
        self.assertIsNone(parse_time("2026-11-25T18:30:00"))
    def test_invalid_link(self):
        self.assertEqual(canonical_url("javascript:alert(1)"),"")
        self.assertEqual(build([row("기업 수주","javascript:alert(1)")])["event_count"],0)
    def test_stock_code(self):
        r=build([row("기업 수주","https://a.example/1",stocks=[["예시","000100"],["예시2","0123A0"]])])
        self.assertEqual([s["code"] for s in r["events"][0]["stocks"]],["000100","0123A0"])
    def test_history(self):
        r=audit({"000100":[{"date":"2022-01-01","title":"YQ==","content":"Yg==","enc":True},
                           {"date":"2022-01-01","title":"YQ==","content":"Yg==","enc":True}]})
        self.assertEqual(r["stock_news_rows"],2)
        self.assertEqual(r["duplicate_stock_date_title"],1)
        self.assertNotIn("title",r)

class SourceTimeTests(unittest.TestCase):
    def test_rss_midnight_rollover(self):
        from news_feed.sources import publication_time
        self.assertEqual(publication_time("Wed, 25 Nov 2026 18:30:00 GMT"),"2026-11-26T03:30:00+09:00")
        self.assertEqual(publication_time("2026-11-26T07:00:00+02:00"),"2026-11-26T14:00:00+09:00")
        self.assertIsNone(publication_time("2026-11-26 07:00:00"))
    def test_portal_does_not_invent_publication(self):
        from unittest.mock import patch
        from news_feed import sources
        html='<a href="https://n.news.naver.com/mnews/article/001/123456">테스트용 뉴스 제목입니다</a>'
        with patch.object(sources,"_get",return_value=html):
            items=sources.fetch_portal("네이버 증권속보","https://news.naver.com/test")
        self.assertEqual(len(items),1)
        self.assertIsNone(items[0]["published_at"])
        self.assertEqual(items[0]["time"],"")

class ArticleIdentityTests(unittest.TestCase):
    def test_distinct_urls_with_same_title(self):
        from news_feed.sources import article_key
        self.assertNotEqual(article_key("https://example.org/a"),article_key("https://example.org/b"))
        self.assertEqual(article_key("https://example.org/a?utm_source=x"),article_key("https://example.org/a"))
        self.assertEqual(article_key("https://example.org/a?id=1") == article_key("https://example.org/a?id=2"),False)
    def test_atom_updated_is_not_published(self):
        from unittest.mock import patch
        from news_feed import sources
        xml='<entry><title>예시 기사</title><link href="https://example.org/a"/><updated>2026-11-26T02:00:00Z</updated></entry>'
        with patch.object(sources,"_get",return_value=xml):
            result=sources.fetch_rss("예시","https://example.org/rss")
        self.assertEqual(len(result),1)
        self.assertIsNone(result[0]["published_at"])
        self.assertTrue(result[0]["observed_at"])
    def test_precise_observation(self):
        r=build([row("기업 수주","https://example.org/a",observed_at="2026-11-26T18:00:25+09:00")])
        self.assertEqual(r["events"][0]["articles"][0]["seen_at"],"2026-11-26T18:00:25+09:00")

if __name__=="__main__":
    unittest.main()
