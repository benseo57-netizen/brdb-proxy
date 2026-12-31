import os
import json
import glob
import asyncio
import smtplib
import requests
import time
import re
import html as html_lib
import xml.etree.ElementTree as ET
import urllib.parse
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timedelta, timezone


def now_kst() -> datetime:
    """GitHub Actions는 UTC 서버 → KST(+9h) 보정."""
    return datetime.utcnow() + timedelta(hours=9)


from playwright.async_api import async_playwright
from google import genai
from google.genai import types as genai_types

# 환경변수
GEMINI_API_KEY = os.environ['GEMINI_API_KEY']
GMAIL_USER     = os.environ['GMAIL_USER']
GMAIL_APP_PASS = os.environ['GMAIL_APP_PASSWORD']
TO_EMAIL       = os.environ['TO_EMAIL']
BCC_EMAIL      = os.environ.get('BCC_EMAIL', '')


# GitHub Pages
GITHUB_USER = "benseo57-netizen"
REPO_NAME   = "brdb-proxy"
WEB_BASE    = f"https://{GITHUB_USER}.github.io/{REPO_NAME}"

PRICE_JSON = "docs/data/prices.json"

# ============================================================
# SMM 시세 설정
# ============================================================
VAT_RATE = 1.13

SPOT_TARGETS = [
    # 2026-12-31: SMM이 옛 사이트(www-old.metal.com)를 닫음(410). 새 사이트 상세 페이지는
    # 가격이 로그인 뒤에 가려져 있어, 로그인 없이 보이는 곳에서 가격을 읽는다.
    #   url       : 상세 페이지 (고시일 확인용, 로그인 없이 날짜는 보임)
    #   price_url : 로그인 없이 가격이 보이는 페이지, price_label 바로 뒤 "숫자 USD/tonne"
    # 새 사이트 USD 가격은 증치세(13%) 포함 → VAT_RATE로 나눠 기존 이력(제외 기준)과 맞춘다.
    {"name": "황산코발트",       "name_en": "Cobalt Sulphate",
     "url": "https://www.metal.com/cobalt/201102250381",
     "price_url": "https://www.metal.com/cobalt", "price_label": "China Cobalt Sulfate",
     "metal_content": 0.205, "metal_label": "Co"},
    {"name": "공업용 탄산리튬",   "name_en": "Industrial Li2CO3",
     "url": "https://www.metal.com/lithium/201905160001",
     "price_url": "https://www.metal.com/", "price_label": "Industrial-Grade Lithium Carbonate"},
    {"name": "배터리용 탄산리튬", "name_en": "Battery Li2CO3",
     "url": "https://www.metal.com/lithium/201102250059",
     "price_url": "https://www.metal.com/", "price_label": "Battery-Grade Lithium Carbonate"},
]

FUTURES_EM = [
    {"name": "탄산리튬 선물", "exchange": "GFEX",
     "url": "https://quote.eastmoney.com/qihuo/lcm.html",
     "ticker": "LC 주력연속", "method": "eastmoney"},
    {"name": "니켈 선물", "exchange": "LME",
     "ticker": "LME·3M", "method": "metalradar"},
]

# 날씨 (Open-Meteo, API 키 불필요)
WEATHER_SPOTS = [
    {"name": "새만금", "lat": 35.9494, "lon": 126.6083},  # 군산시 오식도동
    {"name": "전주시", "lat": 35.7983, "lon": 127.1150},  # 전주시 완산구 평화동
    {"name": "서울",   "lat": 37.5665, "lon": 126.9780},  # 시청 기준
]

# ============================================================
# 피드 정의 (Inoreader 구독 기반)
# ============================================================
# 배터리/EV 전문지 → 화이트리스트 통과 불필요
PUBLISHER_FEEDS_SPECIAL = [
    {"url": "https://batteriesnews.com/feed/",       "source": "Batteries News",      "lang": "en"},
    {"url": "https://chargedevs.com/feed/",          "source": "Charged EVs",         "lang": "en"},
    {"url": "https://www.electrive.net/feed/",       "source": "electrive",           "lang": "en"},
    {"url": "https://www.energy-storage.news/feed/", "source": "Energy Storage News", "lang": "en"},
]

# 종합 매체 → 화이트리스트 검사 필요
PUBLISHER_FEEDS_GENERAL = [
    {"url": "https://www.theguru.co.kr/data/rss/news.xml", "source": "더구루", "lang": "ko"},
    {"url": "http://www.thelec.kr/rss/allArticle.xml",     "source": "디일렉", "lang": "ko"},
]

# 구글 뉴스 — 단순 키워드로 넓게
GOOGLE_FEEDS = [
    {"q": "battery recycling", "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "black mass",        "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "battery scrap",     "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "lithium",           "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "nickel",            "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "cobalt",            "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "LFP",               "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "폐배터리",           "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "사용후배터리",       "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "블랙매스",           "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "배터리 리사이클링",   "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "이차전지",           "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "2차전지",            "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "배터리ON",           "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "전기차 배터리 공급",  "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "리튬",               "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "니켈",               "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "코발트",             "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "성일하이텍",         "lang": "ko", "gl": "KR", "ceid": "KR:ko"},

    # ── 2026-12 추가 ①: 성일 제품·원료 (판매가·매입가 직결) ──
    {"q": "황산니켈 OR 황산코발트",               "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "탄산리튬 OR 수산화리튬",               "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "전구체 OR 양극재 공장",                 "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    {"q": "\"nickel sulphate\" OR \"nickel sulfate\" OR \"cobalt sulphate\" OR \"cobalt sulfate\"",
     "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "\"cobalt hydroxide\" OR \"mixed hydroxide precipitate\" OR MHP nickel",
     "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "\"black mass\" price OR payable",       "lang": "en", "gl": "US", "ceid": "US:en"},
    # ── ② 경쟁 리사이클러·정책 ──
    {"q": "Brunp OR \"GEM Co\" OR Umicore OR cylib OR Fortum battery recycling",
     "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "\"battery regulation\" OR \"battery passport\" EU",
     "lang": "en", "gl": "US", "ceid": "US:en"},
    {"q": "사용후배터리법 OR 배터리 여권 OR 순환자원",   "lang": "ko", "gl": "KR", "ceid": "KR:ko"},
    # ── ③ 현지어: 그 나라 소식은 현지 매체가 가장 먼저 쓴다 ──
    # 인도네시아(니켈·MHP) / 중국(리튬·코발트·폐배터리) / 일본(고객사·제련) /
    # 헝가리·폴란드(해외법인 소재지) / 칠레(리튬) / 독일(EU 재활용)
    {"q": "nikel smelter OR RKAB nikel OR hilirisasi nikel", "lang": "id", "gl": "ID", "ceid": "ID:id"},
    {"q": "daur ulang baterai OR baterai kendaraan listrik", "lang": "id", "gl": "ID", "ceid": "ID:id"},
    {"q": "电池回收 OR 退役动力电池 OR 锂电池回收",  "lang": "zh", "gl": "CN", "ceid": "CN:zh-Hans"},
    {"q": "碳酸锂 OR 硫酸镍 OR 硫酸钴",              "lang": "zh", "gl": "CN", "ceid": "CN:zh-Hans"},
    {"q": "電池 リサイクル OR ブラックマス",          "lang": "ja", "gl": "JP", "ceid": "JP:ja"},
    {"q": "akkumulátor gyár OR akkumulátor újrahasznosítás", "lang": "hu", "gl": "HU", "ceid": "HU:hu"},
    {"q": "recykling baterii OR fabryka baterii",   "lang": "pl", "gl": "PL", "ceid": "PL:pl"},
    {"q": "litio Chile OR litio Argentina",        "lang": "es", "gl": "CL", "ceid": "CL:es-419"},
    {"q": "Batterierecycling OR Schwarzmasse",     "lang": "de", "gl": "DE", "ceid": "DE:de"},
]

# ============================================================
# 노이즈 필터
# ============================================================
NOISE_KEYWORDS = [
    "crypto", "bitcoin", "ethereum", "nft", "dogecoin",
    "게임", "영화", "드라마", "car review", "smartphone review",
    "xiaomi", "samsung galaxy", "iphone", "smartwatch", "okosóra",
    "stock tip",
    "battery etf", "lithium etf", "stocks:", "is it too late",
    "stock surges", "stock falls", "stock rises", "stock drops",
    "shares surge", "shares fall",
    "주가 상승", "주가 하락", "주가 급등", "주가 급락",
    "목표가 상향", "목표가 하향", "목표 주가", "투자의견", "유증", "유상증자",
    "주가 전망", "주가 목표", "증권 리포트", "analyst rating", "price target",
    "buy rating", "sell rating", "52주 신고가", "52주 신저가",
    "상한가", "하한가", "거래량 상위",
    "[ir]", "ir공시", "ir]", "뱅크 리포트", "리포트 브리핑",
    "투자분석", "브랜드 평판", "전환사채",
    "share price", "fundamentals", "dividend", "dividen",
    "ferrochrome", "shadow fleet",
    "flagship sedan", "driving range", "test drive",
    "0-100km", "top speed", "horsepower",
    "eurekaalert", "전자폐기물",
    "续航有", "续航里程", "驾驶里程", "endurance test", "driving range test",
    "cassava", "agriculture", "crop",
    "petro", "petroleum", "oil refin",
    "dow jones", "s&p 500", "nasdaq",
    "blue whale season", "whale watching", "whale migration",
    "motorola", "ipad", "smartphone launch",
    "foldable phone", "razr", "pixel phone", "snapdragon",
    "launched in india", "goes on sale", "pre-order",
    "playstation", "nintendo", "xbox", "gaming", "konzol", "konsol",
    "redmi", "poco", "iqoo", "oneplus", "nothing phone", "hordozható",
    "oppo", "vivo", "realme", "honor phone",
    "táblagép", "diákoknak", "tablet pc",
    "试驾", "续航里程达成率", "驾驶体验",
    "e-waste leader", "ewaste leader", "e-waste market", "ewaste market",
    "paris saint-germain", "psg sponsor", "byd psg",
    "通病集中爆发", "车子开着",
    # 전기차 쿼리 확대 대응
    "신차 출시", "출시 임박", "사전계약", "시승기", "타보니",
    "디자인 공개", "렌더링", "스파이샷", "풀체인지", "페이스리프트",
    "보조금 신청", "충전소 설치",
    "first drive", "road test", "review:", "hands-on",
    "best electric cars", "buying guide", "deals",
    # 종합매체 대응
    "반도체 장비", "디스플레이 패널", "oled 패널", "메모리 반도체",
    # 지자체 보조금 공고
    "구매보조금", "보조금 추가", "추가 지원", "지원 사업 공고",
    "보급사업", "신청 접수", "접수 시작",
    # 충전 인프라 일반
    "충전요금", "충전비", "충전소 확대", "충전기 설치", "이동식 충전",
    "완속충전", "급속충전기", "ladeinfrastruktur", "ladestation",
    # 신차·판매·시승
    "판매 증가", "판매량", "출고", "가격 인하", "할인 판매",
    "주행거리", "제로백", "인테리어",
    "특징주", "급등", "급락",
    # 수소·태양광 (전문지에 섞여 옴)
    "green hydrogen", "수소차", "수소충전", "태양광", "solar panel",
    "photovoltaic", "wind power", "wasserstoff",
    # 보증·보험
    "보증 연장", "warranty", "versicherung", "garantie",
    # 생활 폐기물·소방·시민 캠페인 (사업과 무관)
    "firefighter", "소방", "화재 진압", "불이 나", "전소", "굴삭기",
    "binman", "waste bin", "kerbside", "household waste", "종량제",
    "1회용컵", "일회용컵", "분리배출", "시민 참여", "캠페인",
    "urges residents", "recycling centre fire", "landfill",
    # 완성차 모델·판매 실적
    "kei car", "scenic", "practice squad", "colts", "nfl", "nba",
]

NOISE_SOURCES = [
    "openpr", "prnewswire", "businesswire", "globenewswire", "einpresswire",
    "accesswire", "prnews", "prlog", "marketwired", "newswire", "pr.com", "prweb",
    "discoveryalert", "bravenewcoin", "eurekaalert", "cryptoslate", "coindesk",
    "benzinga", "seekingalpha", "motleyfool", "investopedia", "indexbox",
    "msn", "msn.com", "aol.com", "simplywall.st", "futunn.com", "judal.co.kr",
    "investingnews.com", "thebull.com.au", "marketsmojo.com",
    # 2026-12-07: 호주 주식 정보 사이트. 봇·해외 접속 차단(Cloudflare)으로 링크가 열리지 않음
    "kalkine",
    "switzer.com.au", "nai500.com", "kalkinemedia.com",
    "chartmill", "vozpopuli", "mixvale", "vietnam.vn",
    "ad-hoc-news", "stocktitan",
    "bitget", "belfasttelegraph", "technetbooks", "saudigazette", "techjuice",
    "mexc", "autohome",
    "marketindex.com.au", "harianbasis",
    "newsonair.gov.in", "akashvani", "pib.gov.in", "tradebrains.in",
]

NOISE_URL_PATHS = ["/stock/", "/en/stock/", "/stocks/", "/share-price/", "/equity/"]

NOISE_PAIRS = [
    ("plastic", "recycl"), ("alumin", "recycl"), ("bauxite", "recycl"),
    ("fiber", "recycl"), ("packaging", "recycl"), ("paper", "recycl"),
    ("recycled film", "feedstock"), ("scrap", "alumin"),
    ("e-waste", "phone"), ("e-waste", "electronic"), ("namo", "waste"),
]

_NOISE_RE_KO = re.compile(
    r'(목표\s*주가|목표가)\s*(상향|하향|제시|유지|\d+만원|\d+달러|\d+억)'
    r'|\d+만원\s*(목표|하향|상향)'
    r'|(kb|nh투자|ibk투자|하나|미래에셋|키움|신한투자|대신|삼성|한국투자)증권\s*(전망|상향|하향|제시|목표|리포트|보고서)'
    r'|주가\s*(상승|하락|급등|급락|전망|목표)'
    r'|52주\s*(신고가|신저가)'
    r'|(상한가|하한가|거래정지)'
    r'|(유증|유상증자|전환사채|CB\s*발행)'
    r'|(코스닥|코스피)\s*(거래량|상위|순위)'
    r'|수익률.{0,10}(주가|투자|%)'
    r'|(애널리스트|analyst).{0,15}(전망|목표|제시|rating|target)'
    r'|\[IR\]|\[ir\]|IR공시|IR\s*행사',
    re.IGNORECASE
)

_NOISE_RE_EN = re.compile(
    r'(raises?|cuts?|lifts?|lowers?|maintains?|reiterates?)\s*(price\s*)?target'
    r'|price\s*target\s*(raised|cut|lifted|lowered|increased|decreased)'
    r'|(upgrades?|downgrades?)\s*(to\s*)?(buy|hold|sell|overweight|underweight|neutral)'
    r'|analyst\s*(rating|note|report|target)'
    r'|stock\s*(surges?|soars?|falls?|drops?|rises?|climbs?)\s*\d+\s*%'
    r'|shares\s*(up|down)\s*\d+\s*%'
    r'|(bank of america|goldman sachs|morgan stanley|jpmorgan|daiwa|macquarie|barclays|ubs|citigroup)\s*(raises?|cuts?|initiates?|target)'
    r'|investor\s*(relations|day|briefing)'
    r'|earnings\s*call\s*transcript'
    r'|leads?\s+stock\s+performance'
    r'|share\s*price\s*and\s*fundamentals'
    r'|\d+\.?\d*%\s*(return|gain|rise)\s',
    re.IGNORECASE
)


def is_stock_noise(title: str) -> bool:
    return bool(_NOISE_RE_KO.search(title) or _NOISE_RE_EN.search(title))


WHITELIST = [
    "battery", "배터리", "전지", "이차전지", "사용후배터리", "폐배터리",
    "recycl", "재활용", "순환이용",
    "lithium", "리튬", "nickel", "니켈", "cobalt", "코발트",
    "black mass", "블랙매스",
    "cathode", "양극재", "precursor", "전구체",
    "anode", "electrolyte", "feedstock", "scrap", "스크랩",
    "황산니켈", "황산코발트", "탄산리튬", "수산화리튬",
    "nickel sulfate", "cobalt sulfate", "lithium carbonate", "lithium hydroxide",
    "hydrometallurgy", "hydromet", "hpal",
    "pyrometallurgy", "smelting", "습식제련", "건식제련",
    "lfp", "lithium iron phosphate",
    "gigafactory", "kwh", "mwh", "ev ", "electric vehicle", "전기차",
    "ess", "energy storage", "에너지저장",
    "fastmarkets", "benchmark mineral", "s&p global", "smm",
    "sungeel", "성일", "ascend", "redwood", "cirba", "ecobat", "umicore", "glencore",
    "retriev", "battery resources", "interco", "princeton nuenergy",
    "is eco solution", "fortum", "stena",
    "sk온", "sk on", "lg에너지솔루션", "lg energy solution", "삼성sdi",
    "lg엔솔", "엔솔", "lges", "삼성 sdi", "포퓨처엠",
    "catl", "byd", "panasonic", "northvolt",
    "에코프로비엠", "에코프로", "포스코퓨처엠", "엘앤에프", "성일하이텍",
    "albemarle", "sqm", "ganfeng", "tianqi",
    "pilbara", "liontown", "arcadium", "sigma lithium",
    "circular economy", "생산자책임", "핵심광물", "critical mineral",
    "nikel", "rkef", "ferronickel", "hilirisasi",
    "电池", "回收", "锂", "镍", "钴", "宁德时代", "比亚迪",
    "リサイクル", "電池", "リチウム", "ニッケル", "コバルト",
    # 2026-12 현지어 검색 대응
    "退役电池", "碳酸锂", "硫酸镍", "硫酸钴", "前驱体", "正极",
    "ブラックマス", "硫酸ニッケル", "硫酸コバルト", "炭酸リチウム", "正極材",
    "baterai", "daur ulang", "smelter", "kuota",
    "akkumulátor", "lítium", "újrahasznosít",
    "bateri", "recykling", "litow",
    "litio", "batería", "reciclaje",
    "batterierecycling", "schwarzmasse", "batterie",
    "sulphate", "cobalt hydroxide",
]

# ============================================================
# 관련도 점수 — 본문 추출 대상 선별용
# ============================================================
_SCORE_CORE = [
    ("블랙매스", 12), ("black mass", 12), ("폐배터리", 10), ("사용후배터리", 10),
    ("배터리 재활용", 12), ("battery recycl", 12), ("스크랩", 8), ("battery scrap", 10),
    ("scrap battery", 10), ("scrap batteries", 10), ("spent battery", 10), ("spent batteries", 10),
    ("end-of-life batter", 8),
    ("습식제련", 10), ("hydrometallurg", 10), ("hydromet", 8), ("hpal", 8),
    ("건식제련", 8), ("pyrometallurg", 8), ("direct recycling", 10),
    ("회수율", 6), ("recovery rate", 6), ("지불률", 10), ("payable", 8),
    ("재활용", 6), ("recycl", 6), ("순환이용", 6), ("circular economy", 5),
]

_SCORE_METAL = [
    ("탄산리튬", 8), ("수산화리튬", 8), ("황산니켈", 8), ("황산코발트", 8),
    ("lithium carbonate", 8), ("lithium hydroxide", 8),
    ("nickel sulfate", 8), ("cobalt sulfate", 8),
    ("리튬", 4), ("니켈", 4), ("코발트", 4),
    ("lithium", 4), ("nickel", 4), ("cobalt", 4),
    ("mhp", 6), ("npi", 5), ("ferronickel", 5), ("nickel matte", 6),
    ("양극재", 5), ("전구체", 5), ("cathode", 5), ("precursor", 5),
    ("lfp", 4), ("ncm", 4), ("nca", 4),
    # ESS = 향후 폐배터리 발생원 + 셀 공정 스크랩 발생원
    ("ess 배터리", 7), ("ess용", 7), ("ess 셀", 8), ("ess 수주", 7),
    ("ess 공급", 7), ("ess 증설", 7), ("ess 시장", 5), ("ess 수요", 6),
    ("energy storage battery", 7), ("storage cell", 7), ("lfp ess", 9),
    ("에너지저장장치", 4), ("배터리 셀", 5), ("셀 생산", 5), ("기가팩토리", 5),
]

_SCORE_POLICY = [
    ("수출 규제", 8), ("수입 규제", 8), ("export ban", 8), ("export quota", 8),
    ("바젤", 10), ("basel convention", 10), ("epr", 7),
    ("핵심광물", 7), ("critical mineral", 7),
    ("battery regulation", 7), ("battery passport", 7), ("recycled content", 8),
    ("관세", 5), ("tariff", 5), ("ira", 5), ("rkab", 8), ("quota", 5),
    ("생산 제한", 8), ("production cap", 8), ("export ban", 8), ("수출 금지", 8), ("수출 중단", 8),
    ("폐기물관리법", 10), ("환경부", 5), ("산업부", 5),
    ("공급망", 5), ("supply chain", 5), ("합작", 6), ("joint venture", 6),
    ("인수", 5), ("acquisition", 5), ("증설", 5), ("착공", 5),
]

_SCORE_COMPANY = [
    ("성일하이텍", 15), ("sungeel", 15),
    ("에코프로씨엔지", 10), ("아이에스티엠씨", 10), ("is에코솔루션", 10),
    ("redwood materials", 10), ("ascend elements", 10), ("cirba", 10),
    ("ecobat", 10), ("umicore", 9), ("glencore", 8), ("fortum", 8),
    ("stena", 8), ("li-cycle", 10), ("altilium", 8), ("tozero", 8),
    ("brunp", 9), ("邦普", 9), ("格林美", 9),
    ("catl", 5), ("byd", 4), ("lg에너지솔루션", 4), ("sk온", 4), ("삼성sdi", 4),
    ("lg엔솔", 4), ("lg energy solution", 4), ("sk on", 4), ("samsung sdi", 4),
    ("에코프로비엠", 4), ("포스코퓨처엠", 4), ("엘앤에프", 4),
]

# 2026-12 추가: 현지어 검색 결과도 영어·한국어 기사와 같은 기준으로 점수를 받도록
_SCORE_LOCAL = [
    # 중국어
    ("电池回收", 12), ("退役电池", 10), ("退役动力电池", 10), ("梯次利用", 6), ("回收", 6),
    # "黑粉"은 중국어 속어로 '안티팬' 뜻도 있어 제외 (2026-12 IT 기사 오유입 사례)
    ("碳酸锂", 8), ("氢氧化锂", 8), ("硫酸镍", 8), ("硫酸钴", 8),
    ("锂", 4), ("镍", 4), ("钴", 4), ("前驱体", 5), ("正极", 5), ("出口", 4),
    # 일본어
    ("電池リサイクル", 12), ("ブラックマス", 12), ("リサイクル", 6),
    ("硫酸ニッケル", 8), ("硫酸コバルト", 8), ("炭酸リチウム", 8),
    ("リチウム", 4), ("ニッケル", 4), ("コバルト", 4), ("正極材", 5),
    # 인도네시아어
    ("daur ulang baterai", 12), ("daur ulang", 6), ("baterai", 3), ("nikel", 4),
    ("smelter", 5), ("kuota", 5), ("larangan ekspor", 8), ("hilirisasi", 5),
    # 헝가리어·폴란드어·스페인어·독일어
    ("akkumulátor", 4), ("akkumulátorgyár", 8), ("lítium", 4), ("újrahasznosít", 6),
    ("recykling baterii", 12), ("baterii", 3), ("litowo", 4),
    ("litio", 4), ("reciclaje de baterías", 12),
    ("batterierecycling", 12), ("schwarzmasse", 12),
    # 영국식 철자·중간재
    ("nickel sulphate", 8), ("cobalt sulphate", 8), ("cobalt hydroxide", 8),
    ("mixed hydroxide", 8),
]

_SCORE_PENALTY = [
    ("보조금", -12), ("구매지원", -12), ("충전소", -10), ("충전", -6),
    ("신차", -10), ("시승", -12), ("판매량", -8), ("판매 증가", -8),
    ("주행거리", -10), ("디자인", -8), ("가격 인하", -8),
    ("특징주", -15), ("급등", -12), ("주가", -15),
    ("epc", -10), ("turnkey", -8), ("발전소", -10), ("전력망", -8),
    ("ppa", -8), ("계통연계", -8), ("착공식", -8), ("준공식", -8),
    ("solar farm", -10), ("wind farm", -10), ("인버터", -8),
    ("희토류", -10), ("rare earth", -10), ("prnd", -12), ("네오디뮴", -8),
    ("solar", -10), ("hydrogen", -12), ("수소", -12),
    ("charging", -6), ("charger", -8),
    ("warranty", -8), ("보증", -6),
]

# 성일 사업 구조에 직접 영향을 주는 사건
# ("재활용"이라는 단어가 없어도 원료 조달·거점 운영에 직결되는 것들)
_SCORE_STRUCTURE = [
    # 해외법인 소재지 — 현지 사건은 직접 영향
    ("인디애나", 12), ("indiana battery", 12), ("indiana plant", 12),
    ("indianapolis", -15),   # 미식축구 등 오탐 차단
    ("헝가리", 10), ("hungary", 10), ("ungarn", 10),
    ("폴란드", 10), ("poland", 10), ("polen", 10),
    ("말레이시아", 8), ("malaysia", 8),
    ("인도네시아", 7), ("indonesia", 7),
    ("군산", 4), ("새만금", 4),
    # 셀사 가동 상황 = 스크랩 발생원 변화
    ("가동 중단", 10), ("가동중단", 10), ("생산 차질", 10),
    ("halted", 9), ("suspend", 8), ("shutdown", 9), ("셧다운", 9),
    ("공장 중단", 10), ("감산", 8), ("가동률", 7), ("증산", 6),
    ("공장 신설", 7), ("라인 전환", 7), ("전환 투자", 7),
    # 공급망 재편 — 성일 사업 환경 자체가 바뀌는 사건
    ("중국 의존", 10), ("탈중국", 10), ("de-risking", 8),
    ("현지화", 8), ("내재화", 9), ("수직계열화", 9),
    ("공급망 재편", 10), ("공급망 다변화", 9), ("공급망 안보", 8),
    ("장기 공급", 7), ("장기계약", 7), ("offtake", 8), ("long-term supply", 7),
    ("지분 인수", 7), ("지분 투자", 6), ("합작법인", 7),
    ("정제", 6), ("refining", 6), ("제련", 6), ("smelting", 5),
    ("원료 확보", 8), ("원재료 확보", 8), ("소재 확보", 7),
]

_ALL_SCORES = (_SCORE_CORE + _SCORE_METAL + _SCORE_POLICY +
               _SCORE_COMPANY + _SCORE_STRUCTURE + _SCORE_LOCAL + _SCORE_PENALTY)


def relevance_score(article: dict) -> int:
    """제목+스니펫 기준 관련도. 높을수록 성일 사업과 직결."""
    text  = (article.get("title", "") + " " + article.get("snippet", "")).lower()
    score = sum(pt for kw, pt in _ALL_SCORES if kw in text)

    src = (article.get("source") or "").lower()
    if "smm" in src:
        score += 6
    elif article.get("priority"):
        score += 3

    title = article.get("title", "").lower()
    if any(kw in title for kw, _ in _SCORE_CORE[:8]):
        score += 5
    return score


# 중복 판정 제외 불용어
_STOPWORDS = {
    "the","a","an","to","in","of","on","for","and","or","as","at","by",
    "is","are","be","was","were","it","its","with","from","that","this",
    "has","have","will","not","new","up","down","over","out","after",
    "안","및","등","것","수","위","더","이","그","저","중","해","때","약",
}


# ============================================================
# 유틸
# ============================================================
def decode_entities(text):
    return html_lib.unescape(text or "")


def esc(text):
    return (str(text or "")
            .replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _to_naive_utc(dt):
    """tz-aware면 UTC로 변환 후 naive화. naive면 이미 UTC로 간주."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.replace(tzinfo=None)


def parse_date(pub_str):
    """RSS pubDate → naive UTC datetime.
    시간대 오프셋(+0900, -0400 등)을 반드시 UTC로 환산한다.
    """
    if not pub_str:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return _to_naive_utc(parsedate_to_datetime(pub_str))
    except Exception:
        pass
    try:
        return _to_naive_utc(datetime.fromisoformat(pub_str.replace('Z', '+00:00')))
    except Exception:
        return None


def extract_real_url(url):
    if "google.com/url" in url:
        m = re.search(r'[?&]url=([^&]+)', url)
        if m:
            return urllib.parse.unquote(m.group(1))
    return url


# 제목 비교에서 빼는 공통어: 매체명·정기물 꼬리표·날짜 (2026-12 추가)
# SMM 정기 기사들이 " - Shanghai Metals Market", "[SMM Daily Review]", "December"
# 같은 공통어만으로 서로 중복 판정돼 '폐배터리 시장 일일 동향'이 빠진 사례가 있었다.
_GENERIC_TITLE_WORDS = {
    "smm", "shanghai", "metals", "metal", "market", "daily", "review", "data",
    "summary", "flash", "analysis", "news", "update", "weekly", "morning",
    "meeting", "midday", "report", "price", "prices",
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "단독", "속보", "종합", "기획", "인터뷰",
}


def _strip_source_suffix(title: str) -> str:
    """구글 뉴스 제목 끝 ' - 매체명' / ' | 매체명' 제거."""
    return re.sub(r"\s+[-|–]\s+[^-|–]{2,60}$", "", title.strip())


def _sig_words(title: str) -> set:
    ws = re.sub(r'[^\w\s]', ' ', _strip_source_suffix(title).lower()).split()
    return {w for w in ws if len(w) >= 2 and w not in _STOPWORDS
            and w not in _GENERIC_TITLE_WORDS and not re.fullmatch(r"(19|20)\d\d", w)}


LAST_RUN_JSON   = "docs/data/last_run.json"   # 직전 성공 실행 시각 (커밋됨)
CUTOFF_OVERLAP    = timedelta(hours=12)   # 2026-12-07: 2h→12h. 구글 뉴스가 주말 기사를 늦게 반영해 06시 피드에 빠진 기사를 다음 날 잡기 위함 (이미 보낸 기사는 발송 기록, 5일 넘은 기사는 작성일 필터로 빠짐)
CUTOFF_MAX_BACK = timedelta(days=4)           # 오래 쉬었어도 이보다 멀리 가지 않음
CUTOFF_MIN_WINDOW = timedelta(hours=24)       # 최소 수집 범위

RUN_STARTED_UTC = datetime.utcnow()

# 테스트 모드 (Actions 'Run workflow'에서 test 체크)
#   · 메일은 GMAIL_USER(발신 계정) 한 곳에만. TO_EMAIL·BCC 사용 안 함
#   · 웹은 docs/test/index.html 에만 저장. 실제 브리핑·아카이브는 그대로
#   · 실행 기록(last_run.json)을 남기지 않음 → 정기 실행 수집 범위에 영향 없음
TEST_MODE = os.environ.get("BRIEF_TEST", "").lower() == "true"
# 재현 모드(테스트 전용): docs/data/replay.json의 수집 시작 시각과 '직전 브리프'로 돌린다.
# 이미 보낸 기사 제외를 끄므로, 지난 정규 발송과 같은 후보로 선별 방식을 비교할 수 있다.
REPLAY_MODE = TEST_MODE and os.environ.get("BRIEF_REPLAY", "").lower() == "true"
REPLAY_JSON = "docs/data/replay.json"

# 테스트 모드 전용 감사 기록: 수집된 기사 전부와 각 단계에서 빠진 이유를
# docs/test/audit.json 으로 남긴다 (필터·검색어 점검용). 정기 실행에선 기록 안 함.
AUDIT = []


def _audit(stage: str, reason: str, a: dict = None, **kw):
    if not TEST_MODE:
        return
    rec = {"stage": stage, "reason": reason}
    if a:
        rec.update({k: a.get(k) for k in ("title", "source", "link", "score") if a.get(k) is not None})
        if a.get("pub_date"):
            rec["pub"] = (a["pub_date"] + timedelta(hours=9)).strftime("%m-%d %H:%M")
    rec.update(kw)
    AUDIT.append(rec)


def get_cutoff_utc() -> datetime:
    """기사 수집 시작 시각.

    = min(실행 시각 - 24시간, 직전 성공 실행 - CUTOFF_OVERLAP(12시간)), 최대 4일 전까지.
      · 언제 돌려도 최소 하루치는 모은다 (임시 실행·테스트 포함).
      · 실패·누락으로 24시간 넘게 비었으면 직전 성공 시점까지 넓힌다.
    2026-12 변경 전에는 '어제 00:00 KST(월요일은 3일 전)'였다. GitHub 예약
    실행이 7~21시간씩 밀리면서 창 길이가 25~90시간으로 들쭉날쭉했다.
    """
    now = RUN_STARTED_UTC
    if REPLAY_MODE:
        try:
            with open(REPLAY_JSON, encoding="utf-8") as f:
                c = datetime.fromisoformat(json.load(f)["cutoff"]).replace(tzinfo=None)  # 코드 전체가 naive UTC
            print(f"  [재현 모드] 수집 시작 {c:%Y-%m-%d %H:%M} UTC 고정")
            return c
        except Exception as ex:
            print(f"  W 재현 설정 읽기 실패({ex}) - 평소 규칙으로 진행")
    cutoff = now - CUTOFF_MIN_WINDOW
    try:
        with open(LAST_RUN_JSON, encoding="utf-8") as f:
            last = datetime.fromisoformat(json.load(f)["started_utc"])
        cutoff = min(cutoff, last - CUTOFF_OVERLAP)
    except Exception:
        pass
    return max(cutoff, now - CUTOFF_MAX_BACK)


def save_last_run():
    os.makedirs(os.path.dirname(LAST_RUN_JSON), exist_ok=True)
    with open(LAST_RUN_JSON, "w", encoding="utf-8") as f:
        json.dump({"started_utc": RUN_STARTED_UTC.isoformat(timespec="seconds"),
                   "started_kst": (RUN_STARTED_UTC + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")},
                  f, ensure_ascii=False, indent=1)
    print(f"  실행 기록 저장: {LAST_RUN_JSON}")


# ------------------------------------------------------------
# 이미 보낸 기사 기록 (실행 간 중복 방지)
#   수집 창은 '최소 24시간'이라, 하루에 두 번 돌리거나 정기 실행과
#   수동 실행이 겹치면 같은 기사가 다시 실린다. 실제 발송한 기사의
#   링크·제목을 5일간 기록하고, 다음 실행에서 판정 전에 뺀다.
#   TEST 모드는 읽기만 하고 기록하지 않는다.
# ------------------------------------------------------------
SENT_JSON      = "docs/data/sent.json"
SENT_KEEP_DAYS = 5


def _link_norm(u: str) -> str:
    u = (u or "").strip().lower()
    u = re.sub(r"^https?://(www\.|m\.)?", "", u)
    u = re.sub(r"[?&](utm_[^=&]+|fbclid|gclid|ref)=[^&]*", "", u)
    return u.rstrip("/?&")


def _title_norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", _strip_source_suffix(t or "").lower())


def load_sent() -> dict:
    sent = {"links": {}, "titles": {}, "recent": []}
    try:
        with open(SENT_JSON, encoding="utf-8") as f:
            d = json.load(f)
        for k in sent:
            sent[k] = d.get(k, sent[k])
        return sent
    except FileNotFoundError:
        pass
    except Exception as ex:
        print(f"  W 발송 기록 읽기 실패({ex}) - 빈 기록으로 진행")
        return sent
    # 첫 실행: 마지막으로 발송한 웹 페이지의 기사 링크로 기록을 시작한다
    try:
        h = open("docs/index.html", encoding="utf-8").read()
        day = now_kst().strftime("%Y-%m-%d")
        for href, title in re.findall(r'class="ttl" href="([^"]+)"[^>]*>(.*?)</a>', h, re.S):
            sent["links"][_link_norm(html_lib.unescape(href))] = day
            sent["recent"].append({"date": day, "title": html_lib.unescape(title).strip()})
        print(f"  발송 기록 없음 - 직전 웹 페이지에서 {len(sent['links'])}건으로 시작")
    except Exception:
        pass
    return sent


def save_sent(sent: dict, arts: list):
    day = now_kst().strftime("%Y-%m-%d")
    for a in arts:
        for u in [a.get("link")] + [x.get("link") for x in a.get("also", [])]:
            if u:
                sent["links"][_link_norm(u)] = day
        if a.get("orig_title"):
            sent["titles"][_title_norm(a["orig_title"])] = day
        sent["recent"].append({"date": day, "title": a.get("title", "")})
    old = (now_kst() - timedelta(days=SENT_KEEP_DAYS)).strftime("%Y-%m-%d")
    sent["links"]  = {k: v for k, v in sent["links"].items() if v >= old}
    sent["titles"] = {k: v for k, v in sent["titles"].items() if v >= old}
    sent["recent"] = [r for r in sent["recent"] if r.get("date", "") >= old]
    os.makedirs(os.path.dirname(SENT_JSON), exist_ok=True)
    with open(SENT_JSON, "w", encoding="utf-8") as f:
        json.dump(sent, f, ensure_ascii=False, indent=0)
    print(f"  발송 기록 저장: 링크 {len(sent['links'])}건 (최근 {SENT_KEEP_DAYS}일)")


def drop_already_sent(articles: list, sent: dict) -> list:
    out, n = [], 0
    for a in articles:
        keys = [_link_norm(a.get("real_url") or ""), _link_norm(a.get("link") or "")]
        if any(k and k in sent["links"] for k in keys) or \
           _title_norm(a["title"]) in sent["titles"]:
            n += 1
            _audit("history", "already_sent", a)
            continue
        out.append(a)
    if n:
        print(f"  이전 브리프에 이미 실린 기사 {n}건 제외")
    return out

def _fmt(val, prefix="") -> str:
    if val is None:
        return "—"
    return f"{prefix}{val:,.0f}"


def _pct_color(pct: str) -> str:
    if not pct or pct == "N/A":
        return "#888888"
    return "#c0392b" if "+" in pct else "#2471a3"


# ------------------------------------------------------------
# 시세 기준 시점 표기
# ------------------------------------------------------------
_MON3 = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
         "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def parse_quote_date(s: str):
    """'Sep 03, 2026'(SMM) / '02. September 2026'(westmetall) → datetime"""
    if not s:
        return None
    s = s.strip()
    m = re.match(r"([A-Za-z]{3,})\s+(\d{1,2}),\s*(\d{4})", s)
    if m:
        mon, day, yr = m.group(1), m.group(2), m.group(3)
    else:
        m = re.match(r"(\d{1,2})\.\s*([A-Za-z]{3,})\s*(\d{4})", s)
        if not m:
            return None
        day, mon, yr = m.group(1), m.group(2), m.group(3)
    mi = _MON3.get(mon[:3].lower())
    if not mi:
        return None
    try:
        return datetime(int(yr), mi, int(day))
    except ValueError:
        return None


def make_basis(date_str: str = None, suffix: str = "고시",
               realtime: bool = False, force: tuple = None) -> tuple:
    """(배지 문구, 이상여부) — 기준일을 그대로 노출하고,
       비정상적으로 오래된 경우에만 경고색.
       주말(월요일 실행 시 금요일=3일) + 공휴일 여유 → 4일부터 경고."""
    if force:
        return force
    if realtime:
        return (now_kst().strftime("%m.%d %H:%M KST"), False)
    d = parse_quote_date(date_str)
    if d is None:
        return ("기준일 불명", True)
    lag = (now_kst().date() - d.date()).days
    return (f"{d.month:02d}.{d.day:02d} {suffix}", lag >= 4)


def _em_basis(ts_cst: str) -> tuple:
    """eastmoney 표기 시각(북경시) → KST 배지 문구"""
    if not ts_cst:
        return ("기준시각 불명", True)
    try:
        t = datetime.strptime(ts_cst, "%Y-%m-%d %H:%M:%S") + timedelta(hours=1)
    except ValueError:
        return ("기준시각 불명", True)
    label = f"{t.month:02d}.{t.day:02d} {t.strftime('%H:%M')} KST"
    if (now_kst().date() - t.date()).days >= 1:
        return (f"{label} 전일", True)
    age = (now_kst() - t).total_seconds() / 60
    return ((f"{label} 장중", False) if age <= 30 else (f"{label} 장외", False))


def _basis_badge(text: str, stale: bool = False) -> str:
    """당일=파랑 / 이상=노랑"""
    if not text:
        return ""
    bg, fg = ("#fef3c7", "#92400e") if stale else ("#e0f2fe", "#075985")
    return (f'<span style="display:inline-block;background:{bg};color:{fg};'
            f'font-size:9px;font-weight:700;padding:1px 5px;border-radius:3px;'
            f'margin-left:4px;vertical-align:middle;white-space:nowrap;">'
            f'{esc(text)}</span>')


# ============================================================
# SMM 시세 수집
# ============================================================
def get_usd_cny_rate() -> float:
    try:
        resp = requests.get(
            "https://api.frankfurter.app/latest?from=USD&to=CNY", timeout=10)
        rate = resp.json()["rates"]["CNY"]
        print(f"  환율: 1 USD = {rate:.4f} CNY")
        return rate
    except Exception as e:
        print(f"  환율 조회 실패({e}), 기본값 7.25")
        return 7.25


async def _page_text(page, url: str) -> str:
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(3000)
    return await page.inner_text("body")


_NUM = r"([\d]{1,3}(?:,\d{3})*(?:\.\d+)?)"


async def _scrape_spot(page, target: dict, cache: dict = None) -> dict:
    base  = {"name": target["name"], "name_en": target["name_en"]}
    cache = {} if cache is None else cache
    try:
        # 1) 가격: 로그인 없이 보이는 페이지에서 품목명 바로 뒤 "숫자 USD/tonne" (VAT 포함)
        purl = target["price_url"]
        if purl not in cache:
            cache[purl] = await _page_text(page, purl)
        ptext = cache[purl]
        m = re.search(re.escape(target["price_label"]) +
                      r"\s+(?:SMM-[\w-]+\s+)?" + _NUM + r"\s+USD/t", ptext)
        if not m:
            return {**base, "status": "ERROR: 가격 없음 (페이지 구조 변경 의심)"}
        usd_incl = float(m.group(1).replace(",", ""))
        usd_excl = round(usd_incl / VAT_RATE, 2)

        # 범위 검증 — 파싱 오류로 엉뚱한 값이 들어가는 것 방지
        if not (500 < usd_excl < 200_000):
            return {**base, "status": f"ERROR: 범위 이탈 ({usd_excl})"}

        # 2) 고시일·등락: 상세 페이지 (가격은 로그인 필요하지만 날짜·등락 문구는 보임)
        #    등락은 recalc_spot_change()가 전일 BRDB 기록과 비교해 다시 계산한다.
        raw_dates, change_pct, _asof_txt = [], "N/A", None
        try:
            text = await _page_text(page, target["url"])
            ma = re.search(r"As of ([A-Z][a-z]+ \d{1,2}, \d{4})", text)
            _asof_txt = ma.group(1) if ma else None
            _MON_RE   = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
            raw_dates = re.findall(rf"({_MON_RE}\s+\d{{1,2}},\s+\d{{4}})", text)
            mc_ = re.search(r"price (rose|fell|dropped|declined|increased|decreased) "
                            r"(\d+(?:\.\d+)?)%", text)
            if mc_:
                sign = "-" if mc_.group(1) in ("fell", "dropped", "declined", "decreased") else "+"
                change_pct = f"{sign}{float(mc_.group(2)):.2f}%"
            elif re.search(r"price (was )?(unchanged|flat)", text):
                change_pct = "0.00%"
        except Exception as e:
            print(f"    [{target['name']}] 상세 페이지 읽기 실패({e}) - 날짜 미확인")
        # 고시일: 상세 페이지 설명 문구 "As of December 30, 2026"를 우선 쓴다.
        # (페이지 아래 기간 선택칸 등에 오늘 날짜가 함께 있어 최댓값을 쓰면 하루 앞서 잡힘)
        _today  = now_kst().date()
        _asof   = parse_quote_date(_asof_txt) if _asof_txt else None
        _cands  = [d for d in (parse_quote_date(s) for s in raw_dates)
                   if d and d.date() <= _today]
        _picked = _asof if (_asof and _asof.date() <= _today) else (_cands[0] if _cands else None)

        # 위안화는 새 사이트에서 로그인 없이 안 보여 USD×환율로 환산 (SMM 환율과 0.1~0.2% 차이)
        usd_cny  = target.get("_usd_cny")
        cny_incl = round(usd_incl * usd_cny) if usd_cny else None
        cny_excl = round(cny_incl / VAT_RATE) if cny_incl else None

        mc, ml    = target.get("metal_content"), target.get("metal_label")
        usd_metal = round(usd_excl / mc) if mc else None
        cny_metal = round(cny_excl / mc) if (cny_excl and mc) else None

        date_txt     = _picked.strftime("%b %d, %Y") if _picked else "N/A"
        basis, stale = make_basis(date_txt, "고시")
        print(f"    [{target['name']}] USD {usd_incl:,.2f}(VAT포함) -> {usd_excl:,.2f}(제외) | "
              f"날짜후보 {raw_dates[:3]} -> 채택 {date_txt} | 등락 {change_pct}")

        return {
            **base,
            "date":          date_txt,
            "usd_excl":      usd_excl,  "cny_incl": cny_incl, "cny_excl": cny_excl,
            "usd_metal":     usd_metal, "cny_metal": cny_metal,
            "metal_content": mc, "metal_label": ml,
            "change_pct":    change_pct,
            "basis":         basis, "delayed": stale,
            "cny_src":       "usd_fx",
            "status":        "OK",
        }
    except Exception as e:
        return {**base, "status": f"ERROR: {e}"}


# ------------------------------------------------------------
# GFEX 탄산리튬 — eastmoney (quote.eastmoney.com/qihuo/lcm.html)
# ------------------------------------------------------------
_EM_JS = r"""
() => {
  const t = document.body.innerText.replace(/,/g, '');
  const num = (label) => {
    const m = t.match(new RegExp(label + '[\\s:：]*(-?\\d+(?:\\.\\d+)?)'));
    return m ? parseFloat(m[1]) : null;
  };
  // 헤더의 （2026-09-03 10:04:12） 를 우선 사용, 없으면 페이지 내 가장 늦은 시각
  let ts = null;
  const hm = t.match(/[（(](\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})[）)]/);
  if (hm) {
    ts = hm[1];
  } else {
    const all = [...t.matchAll(/(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})/g)]
      .map(m => m[1]).sort();
    ts = all.length ? all[all.length - 1] : null;
  }
  const pm = t.match(/涨幅[\s:：]*(-?\d+(?:\.\d+)?)\s*%/);
  const sm = t.match(/(?<![昨前])结算[\s:：]*(\d+(?:\.\d+)?)/);

  let last = num('最新');
  if (last === null) {                       // 폴백: 상단 대표가
    const c = [...t.matchAll(/\b(\d{5,6})\b/g)]
      .map(m => parseInt(m[1])).filter(n => n > 30000 && n < 500000);
    last = c.length ? c[0] : null;
  }
  return {
    ts:     ts,
    last:   last,
    prev:   num('昨结算'),
    settle: sm ? parseFloat(sm[1]) : null,
    pct:    pm ? pm[1] : null,
  };
}
"""


async def _scrape_em_futures(page, target: dict) -> dict:
    base = {"name": target["name"], "exchange": target["exchange"],
            "ticker": target["ticker"]}
    try:
        await page.goto(target["url"], wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(5000)

        r    = await page.evaluate(_EM_JS)
        last = r.get("last")
        if last is None or not (30_000 < last < 500_000):
            return {**base, "status": f"ERROR: 가격 파싱 실패({last})"}

        p   = r.get("pct")
        pct = "N/A" if p is None else (f"+{p}%" if float(p) >= 0 else f"{p}%")
        basis, stale = _em_basis(r.get("ts"))
        print(f"  eastmoney LCM: {last} / {pct} / {r.get('ts')} CST")

        return {
            **base, "source": "eastmoney",
            "date":            (r.get("ts") or "")[:10],
            "latest":          round(last),
            "latest_vat_excl": round(last / VAT_RATE),
            "change_pct":      pct,
            "settle":          r.get("settle"),
            "prev_settle":     r.get("prev"),
            "basis":           basis, "delayed": stale,
            "status":          "OK",
        }
    except Exception as e:
        print(f"  eastmoney 오류: {e}")
        return {**base, "status": f"ERROR: {e}"}


def _fetch_westmetall_ni3m() -> dict:
    try:
        url  = "https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash"
        resp = requests.get(url, timeout=12,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        if resp.status_code != 200:
            return {}

        rows = re.findall(
            r'<td[^>]*>\s*(\d{1,2}\.\s*\w+\s*\d{4})\s*</td>'
            r'\s*<td[^>]*>\s*([\d,]+\.?\d*)\s*</td>'
            r'\s*<td[^>]*>\s*([\d,]+\.?\d*)\s*</td>',
            resp.text
        )
        if len(rows) < 2:
            print(f"  westmetall: 행 부족 ({len(rows)}개)")
            return {}

        def p(s): return float(s.replace(",", ""))

        date_t1 = rows[0][0].strip()
        cash_t1, cash_t2 = p(rows[0][1]), p(rows[1][1])
        m3_t1,   m3_t2   = p(rows[0][2]), p(rows[1][2])

        if not (10_000 < cash_t1 < 30_000 and 10_000 < m3_t1 < 30_000):
            return {}

        cash_pct = (cash_t1 - cash_t2) / cash_t2 * 100
        m3_pct   = (m3_t1 - m3_t2) / m3_t2 * 100
        print(f"  westmetall [{date_t1}] Cash ${cash_t1:,.0f} "
              f"({cash_pct:+.2f}%) 3M ${m3_t1:,.0f}")

        return {"cash": cash_t1, "cash_pct": f"{cash_pct:+.2f}%",
                "m3": m3_t1, "m3_pct": f"{m3_pct:+.2f}%", "date": date_t1}
    except Exception as e:
        print(f"  westmetall 오류: {e}")
        return {}


async def _scrape_metalradar_ni3m(page) -> dict:
    result = _fetch_westmetall_ni3m()
    if result:
        return result

    print("  westmetall 실패 → metalradar 시도...")
    try:
        await page.goto(
            "https://metalradar.com/price/nickel/lme/official/3-month/cumulative-volume?includeOrigin=true",
            wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(6000)
        body  = await page.inner_text("body")
        m_ask = re.search(r'Ask\s*\$?([\d,]+\.?\d*)', body)
        if not m_ask:
            return {}
        ask = float(m_ask.group(1).replace(",", ""))
        if not (15_000 < ask < 25_000):
            return {}
        return {"m3": ask, "m3_pct": "N/A",
                "date": now_kst().strftime("%d. %b %Y"), "live": True}
    except Exception as e:
        print(f"  metalradar 오류: {e}")
        return {}


def _fetch_lme_nickel_kpi() -> dict:
    try:
        r = requests.get(
            "https://www.kpi.or.kr/www/contents/lme.asp?CFG_CD=con_09",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                     "Accept": "text/html,*/*;q=0.8",
                     "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8"},
            timeout=10)
        r.encoding = "euc-kr"
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.DOTALL):
            cells = [re.sub(r"<[^>]+>", "", c).strip()
                     for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)]
            cells = [c for c in cells if c]
            if not any("니켈" in c or "(Ni)" in c for c in cells):
                continue
            nums = []
            for c in cells:
                m = re.search(r"([\d,]+\.?\d*)", c)
                if m:
                    try:
                        v = float(m.group(1).replace(",", ""))
                        if 15_000 < v < 25_000:
                            nums.append(v)
                    except ValueError:
                        pass
            if len(nums) >= 2:
                cash, prev = nums[0], nums[1]
                return {"cash": cash, "cash_pct": f"{(cash-prev)/prev*100:+.2f}%",
                        "date": now_kst().strftime("%d. %b %Y")}
    except Exception as e:
        print(f"  LME 니켈 오류(kpi): {e}")
    return {}


async def scrape_smm_prices(usd_cny: float = 7.25) -> dict:
    spot_results, futures_results = [], []
    print("\n[SMM·LME 시세 수집]")

    print("  LME 니켈 수집 중...", end=" ", flush=True)
    wm = _fetch_westmetall_ni3m()
    if wm:
        lme_ni        = {"cash": wm["cash"], "cash_pct": wm["cash_pct"], "date": wm["date"]}
        ni3m_prefetch = wm
        cash_basis    = make_basis(wm["date"], "종가")
        print("OK (westmetall)")
    else:
        lme_ni        = _fetch_lme_nickel_kpi()
        ni3m_prefetch = None
        cash_basis    = ("전일 종가", True)
        print("OK (kpi)" if lme_ni else "W 실패")

    CHROMIUM_ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    BROWSER_UA    = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=CHROMIUM_ARGS)
        ctx     = await browser.new_context(user_agent=BROWSER_UA, locale="en-US")
        page    = await ctx.new_page()

        spot_cache = {}
        for t in SPOT_TARGETS:
            print(f"  현물: {t['name']} ...", end=" ", flush=True)
            r = await _scrape_spot(page, {**t, "_usd_cny": usd_cny}, spot_cache)
            spot_results.append(r)
            print("OK" if r["status"] == "OK" else f"W {r['status']}")

            if t["name"] == "황산코발트":
                if lme_ni:
                    spot_results.append({
                        "name": "니켈", "name_en": "LME Nickel", "source": "LME",
                        "date": lme_ni["date"], "usd_excl": lme_ni["cash"],
                        "cny_incl": None, "cny_excl": round(lme_ni["cash"] * usd_cny),
                        "usd_metal": None, "cny_metal": None,
                        "metal_content": None, "metal_label": None,
                        "change_pct": lme_ni["cash_pct"],
                        "basis": cash_basis[0], "delayed": cash_basis[1],
                        "status": "OK",
                    })
                else:
                    spot_results.append({"name": "니켈", "name_en": "LME Nickel",
                                         "source": "LME", "status": "ERROR: 수집 실패"})
            await asyncio.sleep(2)

        if ni3m_prefetch:
            ni3m = ni3m_prefetch
        else:
            print("  LME 3M 수집 중...", end=" ", flush=True)
            ni3m = await _scrape_metalradar_ni3m(page)
        if not ni3m:
            print("W 3M 실패")

        for t in FUTURES_EM:
            print(f"  선물: {t['name']}({t['exchange']}) ...", end=" ", flush=True)

            if t.get("method") == "eastmoney":
                r = await _scrape_em_futures(page, t)
                futures_results.append(r)
                print("OK" if r["status"] == "OK" else f"W {r['status']}")
                try:
                    await asyncio.wait_for(browser.close(), timeout=8.0)
                except Exception:
                    pass
                browser = await p.chromium.launch(headless=True, args=CHROMIUM_ARGS)
                ctx     = await browser.new_context(user_agent=BROWSER_UA, locale="en-US")
                page    = await ctx.new_page()

            elif t.get("method") == "metalradar":
                if ni3m:
                    b3 = (make_basis(realtime=True) if ni3m.get("live")
                          else make_basis(ni3m["date"], "종가"))
                    r = {"name": t["name"], "exchange": "LME", "ticker": "LME·3M",
                         "source": "metalradar.com", "date": ni3m["date"],
                         "latest": round(ni3m["m3"]),
                         "latest_vat_excl": round(ni3m["m3"] * usd_cny),
                         "change_pct": ni3m["m3_pct"],
                         "basis": b3[0], "delayed": b3[1], "status": "OK"}
                    print("OK")
                else:
                    r = {"name": t["name"], "exchange": "LME", "ticker": "LME·3M",
                         "status": "ERROR: 수집 실패"}
                    print("W 실패")
                futures_results.append(r)

        await browser.close()

    return {"spot": spot_results, "futures": futures_results}


def compute_spreads(price_data: dict) -> dict:
    spot_map    = {r["name"]: r for r in price_data["spot"] if r.get("status") == "OK"}
    futures_map = {r["exchange"]: r for r in price_data["futures"] if r.get("status") == "OK"}
    spreads     = {}

    lc_data = futures_map.get("GFEX", {})
    lc_s    = spot_map.get("공업용 탄산리튬", {}).get("cny_excl")
    lc_f    = lc_data.get("latest_vat_excl")
    if lc_s and lc_f:
        diff = lc_s - lc_f
        spreads["탄산리튬"] = {
            "spot": lc_s, "futures": lc_f,
            "ticker": lc_data.get("ticker", "GFEX·LC").split("·")[-1],
            "spread": diff, "spread_pct": diff / lc_f * 100,
            "structure": "백워데이션" if diff > 0 else "콘탱고"}

    ni_f = futures_map.get("LME", {}).get("latest")
    ni_s = spot_map.get("니켈", {}).get("usd_excl")
    if ni_s and ni_f:
        diff = ni_s - ni_f
        spreads["니켈"] = {
            "spot_metal": ni_s, "futures": ni_f, "ticker": "3M",
            "spread": diff, "spread_pct": diff / ni_f * 100,
            "structure": "백워데이션" if diff > 0 else "콘탱고", "unit": "USD"}

    return spreads


def format_price_for_prompt(price_data: dict, usd_cny: float, spreads: dict) -> str:
    lines = [f"수집: {now_kst().strftime('%H:%M')} KST | USD/CNY: {usd_cny:.2f}"]

    lines.append("\n[현물 - 증치세제외 기준]")
    for r in price_data["spot"]:
        if r.get("status") != "OK" or r.get("usd_excl") is None:
            continue
        ms = ""
        if r.get("usd_metal"):
            ms = f" | {r['metal_label']}금속환산: ${r['usd_metal']:,.0f}"
        lines.append(f"  {r['name']}: ${r['usd_excl']:,.0f}/t{ms}"
                     f" | CNY{r.get('cny_excl') or 0:,.0f} | {r['change_pct']}"
                     f" | 기준: {r.get('basis','N/A')}")

    lines.append("\n[선물 - 증치세제외 환산]")
    for r in price_data["futures"]:
        if r.get("status") != "OK":
            continue
        ve = r.get("latest_vat_excl")
        ue = round(ve / usd_cny) if ve else None
        lines.append(f"  {r['name']}({r.get('ticker','')}): ${ue:,.0f} / CNY{ve:,.0f}"
                     f" | {r['change_pct']} | 기준: {r.get('basis','N/A')}")

    lines.append("\n[현선물 스프레드]")
    if "탄산리튬" in spreads:
        s = spreads["탄산리튬"]
        lines.append(f"  탄산리튬({s['ticker']}): 현물CNY{s['spot']:,.0f} vs 선물CNY{s['futures']:,.0f}"
                     f" -> {s['structure']} ({s['spread']:+,.0f}, {s['spread_pct']:+.1f}%)")
    if "니켈" in spreads:
        s = spreads["니켈"]
        lines.append(f"  니켈LME(3M): Cash${s['spot_metal']:,.0f} vs 3M${s['futures']:,.0f}"
                     f" -> {s['structure']} ({s['spread']:+,.0f}, {s['spread_pct']:+.1f}%)")

    return "\n".join(lines)


# SMM 상세 페이지의 등락 표기는 0(0%)로 굳어 있는 경우가 있어(2026-12 확인),
# 전일 BRDB 기록(USD, VAT 제외)과 비교해 직접 계산한다.
# SMM 로그인 이력의 Change 열과 같은 기준(USD 환산가 차이)이라 환율 변동도 포함된다.
_SPOT_HIST_KEY = {"황산코발트": "co", "공업용 탄산리튬": "li_ind", "배터리용 탄산리튬": "li_bat"}


def recalc_spot_change(price_data: dict) -> None:
    if not price_data:
        return
    try:
        with open(PRICE_JSON, encoding="utf-8") as f:
            hist = json.load(f)
    except Exception as e:
        print(f"  W 등락 계산용 이력 읽기 실패({e}) - SMM 표기 유지")
        return
    today = now_kst().strftime("%Y-%m-%d")
    prev  = next((h for h in reversed(hist) if h.get("date", "") < today), None)
    if not prev:
        return
    for r in price_data.get("spot", []):
        key = _SPOT_HIST_KEY.get(r.get("name"))
        cur, old = r.get("usd_excl"), (prev.get(key) if key else None)
        if r.get("status") != "OK" or not cur or not old:
            continue
        diff = cur - old
        pct  = diff / old * 100
        txt  = "0.00%" if abs(pct) < 0.005 else f"{pct:+.2f}%"
        print(f"  [등락 재계산] {r['name']}: {old:,.2f} -> {cur:,.2f} "
              f"({diff:+,.2f}) {txt} (SMM 표기 {r.get('change_pct')}, 전일 기록 {prev['date']})")
        r["change_pct"], r["change_abs"], r["change_src"] = txt, round(diff, 2), "brdb_hist"


def append_price_history(price_data: dict, usd_cny: float) -> list:
    """당일 시세를 JSON에 누적하고 전체 이력 반환"""
    os.makedirs(os.path.dirname(PRICE_JSON), exist_ok=True)

    hist = []
    if os.path.exists(PRICE_JSON):
        try:
            with open(PRICE_JSON, encoding="utf-8") as f:
                hist = json.load(f)
        except Exception as e:
            print(f"  시세 이력 읽기 실패({e}) - 새로 시작")

    spot = {r["name"]: r for r in (price_data or {}).get("spot", [])
            if r.get("status") == "OK"}
    fut  = {r["exchange"]: r for r in (price_data or {}).get("futures", [])
            if r.get("status") == "OK"}

    gfex  = fut.get("GFEX", {}) or {}
    lc_ve = gfex.get("latest_vat_excl")

    row = {
        "date":     now_kst().strftime("%Y-%m-%d"),
        "usd_cny":  round(usd_cny, 4),
        "ni":       spot.get("니켈", {}).get("usd_excl"),
        "ni_3m":    fut.get("LME", {}).get("latest"),
        "ni_basis": spot.get("니켈", {}).get("basis"),
        "co":       spot.get("황산코발트", {}).get("usd_excl"),
        "co_metal": spot.get("황산코발트", {}).get("usd_metal"),
        "li_ind":   spot.get("공업용 탄산리튬", {}).get("usd_excl"),
        "li_bat":   spot.get("배터리용 탄산리튬", {}).get("usd_excl"),
        # 위안화 원가(VAT 포함) - 환율 효과와 실제 가격 변동을 나눠 보기 위해 저장
        "co_cny":     spot.get("황산코발트", {}).get("cny_incl"),
        "li_ind_cny": spot.get("공업용 탄산리튬", {}).get("cny_incl"),
        "li_bat_cny": spot.get("배터리용 탄산리튬", {}).get("cny_incl"),
        "lc_fut":   round(lc_ve / usd_cny) if lc_ve else None,
        # 월물 교체 감지용 — 오늘 昨结算 != 어제 结算 이면 주력 월물이 바뀐 날
        "lc_settle": gfex.get("settle"),
        "lc_prev":   gfex.get("prev_settle"),
    }

    hist = [h for h in hist if h.get("date") != row["date"]]
    hist.append(row)
    hist.sort(key=lambda x: x["date"])

    with open(PRICE_JSON, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False, indent=1)

    print(f"  시세 이력 저장: {len(hist)}일치")
    return hist


# ============================================================
# 기사 수집
# ============================================================
_CROSS_LANG_COMPANIES = [
    "sqm", "albemarle", "ganfeng", "tianqi", "pilbara", "liontown",
    "arcadium", "sigma lithium", "glencore", "umicore", "northvolt",
    "catl", "byd", "panasonic", "ascend elements", "redwood materials",
    "cirba", "ecobat", "sungeel", "성일",
]


def _pre_cluster_articles(articles: list) -> list:
    kept = []

    def _key_numbers(title: str) -> set:
        return set(re.findall(r'\d+\.?\d*%|\$[\d,]+[BMK]?|\d{2,}', title))

    for a in articles:
        lang_a  = a.get("lang", "")
        words_a = _sig_words(a["title"])
        nums_a  = _key_numbers(a["title"])
        lt_a    = a["title"].lower()
        len_a   = len(a.get("body", "") or a.get("snippet", ""))

        merged = False
        for i, b in enumerate(kept):
            lt_b    = b["title"].lower()
            words_b = _sig_words(b["title"])
            len_b   = len(b.get("body", "") or b.get("snippet", ""))

            if b.get("lang", "") == lang_a and len(words_a & words_b) >= 5:
                if len_a > len_b:
                    kept[i] = a
                merged = True
                break

            nums_b = _key_numbers(b["title"])
            if nums_a and nums_b and len(nums_a & nums_b) >= 2:
                if any(co in lt_a and co in lt_b for co in _CROSS_LANG_COMPANIES):
                    if len_a > len_b:
                        kept[i] = a
                    merged = True
                    break

        if not merged:
            kept.append(a)

    removed = len(articles) - len(kept)
    if removed > 0:
        print(f"  pre-clustering: {removed}건 통합 → {len(kept)}건")
    return kept


def _parse_feed(url: str, source_fixed: str = None, lang: str = "en",
                is_special: bool = False, cutoff: datetime = None,
                seen: set = None, max_items: int = 40) -> list:
    """RSS 피드 하나를 읽어 기사 리스트 반환"""
    out = []
    try:
        resp = requests.get(url, timeout=20,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        if resp.status_code != 200:
            print(f"  [{source_fixed or url[:40]}] HTTP {resp.status_code}")
            return out

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as pe:
            # 일부 매체는 XML이 깨진 채로 옴 → 유효한 <item> 구간만 복구
            raw   = resp.content.decode("utf-8", errors="ignore")
            items = re.findall(r"<item[\s>].*?</item>", raw, re.DOTALL)
            if not items:
                print(f"  [{source_fixed or url[:40]}] XML 파싱 실패: {pe}")
                return out
            patched = "<rss><channel>" + "".join(items) + "</channel></rss>"
            try:
                root = ET.fromstring(patched.encode("utf-8"))
                print(f"  [{source_fixed or url[:40]}] XML 복구 ({len(items)}개 item)")
            except ET.ParseError:
                print(f"  [{source_fixed or url[:40]}] XML 복구 실패")
                return out

        for entry in root.findall(".//item")[:max_items]:
            title = decode_entities((entry.findtext("title") or "").strip())
            link  = extract_real_url((entry.findtext("link") or "").strip())
            if not title or not link or (seen is not None and link in seen):
                continue

            pub_date = parse_date((entry.findtext("pubDate") or "").strip())
            if not pub_date or (cutoff and pub_date < cutoff):
                continue

            snippet = decode_entities(
                re.sub(r'<[^>]+>', '', entry.findtext("description") or ""))[:400]

            if source_fixed:
                source = source_fixed
            else:
                src_el = entry.find("source")
                source = src_el.text.strip() if src_el is not None else ""
                # 구글 뉴스 경유 SMM 기사는 매체명이 'Shanghai Metals Market'으로 온다.
                # 'SMM'으로 맞춰야 점수 가산·프롬프트의 SMM 우선 규칙이 적용된다.
                if "metal.com" in link.lower() or "shanghai metals market" in source.lower():
                    source = "SMM Metal"

            lt, ls, ll = title.lower(), source.lower(), link.lower()
            combined   = (title + " " + snippet).lower()
            _a = {"title": title, "source": source, "link": link, "pub_date": pub_date}
            _q = urllib.parse.unquote(re.search(r"q=([^&]+)", url).group(1)) if "news.google.com" in url else (source_fixed or "")

            hit = [k for k in NOISE_KEYWORDS if k in lt]
            if hit:
                _audit("filter", "noise_kw", _a, hit=hit, feed=_q); continue
            hit = [f"{x}+{y}" for x, y in NOISE_PAIRS if x in lt and y in lt]
            if hit:
                _audit("filter", "noise_pair", _a, hit=hit, feed=_q); continue
            if is_stock_noise(title):
                _audit("filter", "stock_regex", _a, feed=_q); continue

            if not is_special:
                # 구글 뉴스 경유 링크는 무작위 코드라 짧은 매체명(msn 등)이 우연히
                # 걸린다(2026-12 실측). 구글 링크는 검사하지 않고 매체명만 본다.
                ll_chk = "" if "news.google.com" in ll else ll
                hit = [x for x in NOISE_SOURCES if x in ls or x in ll_chk]
                if hit:
                    _audit("filter", "noise_source", _a, hit=hit, feed=_q); continue
                if any(p in ll_chk for p in NOISE_URL_PATHS):
                    _audit("filter", "noise_url", _a, feed=_q); continue

            # 구글 경유 SMM 기사도 SMM RSS·목록과 같은 품목 기준(SMM_KEYWORDS)을 적용
            # (철강·알루미늄·주석 등 SMM 일반 시황 차단)
            if source == "SMM Metal" and not any(k in combined for k in SMM_KEYWORDS):
                _audit("filter", "smm_offtopic", _a, feed=_q); continue

            # electrive=EV충전, Energy Storage News=ESS 전문지라
            # 전문지도 화이트리스트를 통과해야 함
            if not any(w in combined for w in WHITELIST):
                _audit("filter", "not_whitelist", _a, feed=_q); continue
            _audit("filter", "pass", _a, feed=_q,
                   wl=[w for w in WHITELIST if w in combined][:5])

            if seen is not None:
                seen.add(link)

            out.append({
                "title": title, "link": link, "source": source,
                "pub": (entry.findtext("pubDate") or "").strip(),
                "pub_date": pub_date, "lang": lang,
                "snippet": snippet, "priority": is_special,
            })
    except Exception as e:
        print(f"  [{source_fixed or url[:40]}] 오류: {e}")
    return out


SMM_KEYWORDS = {
    "nickel", "cobalt", "lithium", "battery", "recycl", "black mass",
    "cathode", "precursor", "sulfate", "hydroxide", "carbonate",
    "mhp", "npi", "lfp", "ncm", "nca", "battery scrap",
}

# ------------------------------------------------------------
# SMM 뉴스 목록 페이지 (RSS 대체)
# ------------------------------------------------------------
# 2026-12-03부터 SMM RSS(the_latest.xml)가 기사 0건인 빈 목록을 준다.
# 같은 시기 기사 주소가 숫자 ID → 코드 ID로 바뀌어 사이트 개편 영향으로 추정.
# RSS가 비면 품목별 목록 페이지를 Playwright로 읽는다(스크립트로 그려지는 페이지).
# 페이지 상단에는 품목과 무관한 추천 기사가 고정돼 있으므로
# 날짜·키워드 필터를 RSS와 똑같이 거친다.
SMM_WEB_PAGES = [
    "https://news.metal.com/nickel",
    "https://news.metal.com/new-energy",
]
_SMM_WEB_JS = r"""() => {
  const DATE=/([A-Z][a-z]{2} \d{2}, \d{4} \d{2}:\d{2}) \(GMT\+8\)|(\d+)\s*(mins?|minutes?|hrs?|hours?|days?)\s+ago/;
  const seen=new Set(), out=[];
  for (const a of document.querySelectorAll('a[href*="/newscontent/"]')) {
    const href=new URL(a.getAttribute('href'), location.href).href.split('?')[0];
    if (seen.has(href)) continue;
    let el=a, txt='', m=null;
    for (let i=0;i<6 && el;i++){
      // 다른 기사 링크까지 품는 상위 요소로는 올라가지 않는다 (옆 기사 시각 오인 방지)
      const hs=new Set([...el.querySelectorAll('a[href*="/newscontent/"]')].map(x=>x.getAttribute('href').split('?')[0]));
      if (hs.size>1) break;
      txt=el.innerText||''; m=txt.match(DATE); if (m) break; el=el.parentElement;
    }
    if (!m) continue;                       // 시각 없는 사이드바(인기기사) 제외
    const title=(a.innerText||a.getAttribute('title')||'').trim().split('\n')[0].trim();
    if (!title) continue;
    seen.add(href);
    out.push({href, title, date:m[0], text:txt.slice(0,600)});
  }
  return out;
}"""


def _parse_smm_web_date(s: str, now_utc: datetime):
    """'Dec 01, 2026 16:17 (GMT+8)' 또는 '21 hours ago' → naive UTC."""
    m = re.match(r"([A-Z][a-z]{2} \d{2}, \d{4} \d{2}:\d{2}) \(GMT\+8\)", s)
    if m:
        return datetime.strptime(m.group(1), "%b %d, %Y %H:%M") - timedelta(hours=8)
    m = re.match(r"(\d+)\s*(min|minute|hr|hour|day)s?\s+ago", s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now_utc - {"min": timedelta(minutes=n), "minute": timedelta(minutes=n),
                          "hr": timedelta(hours=n), "hour": timedelta(hours=n),
                          "day": timedelta(days=n)}[unit]
    return None


async def fetch_smm_web(cutoff: datetime) -> list:
    """SMM 품목별 목록 페이지에서 기사 후보(필터 전)를 모은다. 실패해도 [] 반환."""
    now = datetime.utcnow()
    found, seen = [], set()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            try:
                page = await browser.new_page(user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"))
                for url in SMM_WEB_PAGES:
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
                        await page.wait_for_selector('a[href*="/newscontent/"]', timeout=20000)
                        await page.wait_for_timeout(2500)
                        items = await page.evaluate(_SMM_WEB_JS)
                    except Exception as e:
                        print(f"  SMM 목록 {url.rsplit('/', 1)[-1]}: 실패({str(e)[:80]})")
                        continue
                    n = 0
                    for it in items:
                        if it["href"] in seen:
                            continue
                        seen.add(it["href"])
                        pub = _parse_smm_web_date(it["date"], now)
                        if pub is None:
                            continue
                        snippet = it["text"].replace(it["title"], "").replace(it["date"], "")
                        snippet = re.sub(r"\s+", " ", snippet).strip()[:400]
                        found.append({"title": it["title"], "link": it["href"],
                                      "snippet": snippet, "pub_date": pub})
                        n += 1
                    print(f"  SMM 목록 {url.rsplit('/', 1)[-1]}: {n}건")
            finally:
                await browser.close()
    except Exception as e:
        print(f"  SMM 목록 오류: {e}")
    return found


def _filter_smm_web(cands: list, cutoff: datetime, existing_titles: list,
                    max_fetch: int = 5) -> list:
    """RSS와 같은 기준: 날짜 → 키워드 → 제목 중복 → 최신순 상위 max_fetch."""
    out, sk_kw, sk_date, sk_dup = [], 0, 0, 0
    titles = list(existing_titles)
    smm_cutoff = (cutoff - timedelta(hours=8)) if cutoff else None   # RSS와 같은 여유
    for c in sorted(cands, key=lambda x: x["pub_date"], reverse=True):
        if smm_cutoff and c["pub_date"] < smm_cutoff:
            sk_date += 1; continue
        if not any(k in (c["title"] + " " + c["snippet"]).lower() for k in SMM_KEYWORDS):
            sk_kw += 1; continue
        wn = _sig_words(c["title"])
        if any(len(wn & _sig_words(t)) >= 4 for t in titles):
            sk_dup += 1; continue
        out.append({"title": c["title"], "link": c["link"], "snippet": c["snippet"],
                    "source": "SMM Metal", "priority": False,
                    "pub_date": c["pub_date"], "pub": c["pub_date"].strftime("%Y-%m-%d"),
                    "lang": "en"})
        titles.append(c["title"])
        if len(out) >= max_fetch:
            break
    print(f"  SMM 목록 선별: {len(out)}건 (제외 키워드{sk_kw}/날짜{sk_date}/중복{sk_dup})")
    return out


def _fetch_smm_rss(max_fetch: int = 5, cutoff: datetime = None,
                   existing_titles: list = None) -> list:
    RSS_URL = "https://rss.metal.com/news/the_latest.xml"
    RELEVANT_METALS = {
        "new energy", "lithium battery", "nickel", "cobalt",
    }
    existing_titles = existing_titles or []

    def _parse_pubdate(s: str):
        try:
            return datetime.strptime(s.strip(), "%H:%M:%S %b %d, %Y")
        except Exception:
            return None

    def _title_dup(title: str) -> bool:
        wn = _sig_words(title)
        return any(len(wn & _sig_words(t)) >= 4 for t in existing_titles)

    try:
        resp = requests.get(RSS_URL, timeout=15,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        if resp.status_code != 200:
            print(f"  SMM RSS: HTTP {resp.status_code}")
            return []

        root = ET.fromstring(resp.content)
        articles = []
        sk_metal = sk_date = sk_dup = 0

        for item in root.findall(".//item"):
            metal_el   = item.find("metal")
            metal_text = (metal_el.text or "").lower() if metal_el is not None else ""
            metals     = {m.strip() for m in metal_text.split(",")}
            if not (metals & RELEVANT_METALS):
                sk_metal += 1
                continue

            title_el = item.find("title")
            title    = (title_el.text or "").strip() if title_el is not None else ""
            if not title:
                continue

            pub_el   = item.find("pubDate")
            pub_str  = (pub_el.text or "").strip() if pub_el is not None else ""
            pub_date = _parse_pubdate(pub_str)
            if pub_date is None:
                sk_date += 1
                continue

            smm_cutoff = (cutoff - timedelta(hours=8)) if cutoff else None
            if smm_cutoff and pub_date < smm_cutoff:
                sk_date += 1
                continue

            link_el = item.find("link")
            link    = (link_el.text or "").strip() if link_el is not None else ""
            if not link:
                continue

            desc_el = item.find("description")
            snippet = (desc_el.text or "").strip()[:400] if desc_el is not None else ""

            combined = (title + " " + snippet).lower()
            if not any(k in combined for k in SMM_KEYWORDS):
                sk_metal += 1
                continue

            if _title_dup(title):
                sk_dup += 1
                continue

            articles.append({
                "title": title, "link": link, "snippet": snippet,
                "source": "SMM Metal", "priority": False,
                "pub_date": pub_date, "pub": pub_date.strftime("%Y-%m-%d"),
                "lang": "en",
            })
            existing_titles.append(title)

            if len(articles) >= max_fetch:
                break

        print(f"  SMM RSS: {len(articles)}건 (제외 {sk_metal}/{sk_date}/{sk_dup})")
        return articles
    except Exception as e:
        print(f"  SMM RSS 오류: {e}")
        return []


def collect_rss(smm_web: list = None):
    now        = datetime.utcnow()
    cutoff     = get_cutoff_utc()
    cutoff_kst = cutoff + timedelta(hours=9)
    print(f"  [날짜 필터] {cutoff_kst.strftime('%Y-%m-%d %H:%M')} KST 이후")

    raw, seen = [], set()

    print("\n[전문 매체 수집]")
    for f in PUBLISHER_FEEDS_SPECIAL:
        got = _parse_feed(f["url"], f["source"], f["lang"],
                          is_special=True, cutoff=cutoff, seen=seen)
        print(f"  {f['source']}: {len(got)}건")
        raw += got
        time.sleep(0.2)

    for f in PUBLISHER_FEEDS_GENERAL:
        got = _parse_feed(f["url"], f["source"], f["lang"],
                          is_special=False, cutoff=cutoff, seen=seen)
        print(f"  {f['source']}: {len(got)}건")
        raw += got
        time.sleep(0.2)

    print("\n[구글 뉴스 수집]")
    g_total = 0
    for item in GOOGLE_FEEDS:
        q   = urllib.parse.quote(item["q"] + " when:3d")
        url = (f"https://news.google.com/rss/search?q={q}"
               f"&hl={item['lang']}&gl={item['gl']}&ceid={item['ceid']}"
               f"&num=50&cb={int(now.timestamp())}")
        got = _parse_feed(url, None, item["lang"],
                          is_special=False, cutoff=cutoff, seen=seen, max_items=50)
        g_total += len(got)
        raw += got
        time.sleep(0.4)   # 2026-12: 검색어가 늘어 429 방지용 간격 확대
    print(f"  구글 뉴스 합계: {g_total}건")

    raw.sort(key=lambda x: x.get("pub_date") or datetime.min, reverse=True)

    company_day_count, deduped = {}, []
    for a in raw:
        words = _sig_words(a["title"])
        if any(len(words & _sig_words(b["title"])) >= 5 for b in deduped):
            _audit("dedup", "similar_title", a); continue

        tl      = a["title"].lower()
        pub_day = a["pub_date"].strftime("%Y-%m-%d") if a.get("pub_date") else "unknown"
        is_dup  = False
        for co in ["lg에너지솔루션", "sk온", "삼성sdi", "에코프로비엠", "catl", "byd"]:
            if co in tl:
                k = f"{co}_{pub_day}"
                company_day_count[k] = company_day_count.get(k, 0) + 1
                if company_day_count[k] > 3:
                    is_dup = True
                    _audit("dedup", f"company_cap:{co}", a)
                break
        if not is_dup:
            deduped.append(a)

    smm_direct = _fetch_smm_rss(cutoff=cutoff,
                                existing_titles=[a["title"] for a in deduped])
    if not smm_direct and smm_web:
        print("  SMM RSS가 비어 목록 페이지로 대체")
        smm_direct = _filter_smm_web(smm_web, cutoff, [a["title"] for a in deduped])
    for a in smm_direct:
        if not any(a["link"] == x.get("link") for x in deduped):
            deduped.append(a)

    deduped = _pre_cluster_articles(deduped)

    sc = sum(1 for a in deduped if "SMM" in a.get("source", ""))
    pc = sum(1 for a in deduped if a.get("priority"))

    dts = [a["pub_date"] for a in deduped if a.get("pub_date")]
    if dts:
        rng = (f"{(min(dts)+timedelta(hours=9)).strftime('%m-%d %H:%M')} ~ "
               f"{(max(dts)+timedelta(hours=9)).strftime('%m-%d %H:%M')} KST")
    else:
        rng = "날짜 없음"

    print(f"\n수집: {len(raw)}건 → 최종 {len(deduped)}건 (SMM:{sc} / 전문지:{pc})")
    print(f"  기사 날짜 범위: {rng}")
    return deduped


# ============================================================
# 본문 추출
# ============================================================
def fetch_body(real_url):
    try:
        resp = requests.get(f"https://r.jina.ai/{real_url}",
                            timeout=(10, 45), headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            return resp.text[:3000]
        print(f"  Jina {resp.status_code}")
    except Exception as e:
        print(f"Jina 오류: {e}")
    return ""


def _decode_gnews(link: str) -> str | None:
    """구글 뉴스 링크에 담긴 실제 기사 주소를 구글에 물어 풀어낸다 (브라우저 리다이렉트 2회 실패 시 보조).
    googlenewsdecoder 라이브러리 사용. 구글이 방식을 바꾸면 실패할 수 있어 보조로만 쓴다."""
    try:
        from googlenewsdecoder import gnewsdecoder
        r = gnewsdecoder(link, timeout=10)
        u = r.get("decoded_url") if isinstance(r, dict) and r.get("success") else None
        if u and not re.fullmatch(r"https?://[^/]+/?(index\.\w+)?/?", u):
            return u
    except Exception as e:
        print(f"  구글 주소 풀기 실패: {str(e)[:60]}")
    return None


async def get_real_url(page, cbm_url, wait_ms: int = 10000):
    try:
        await page.goto(cbm_url, wait_until="commit", timeout=15000)
    except Exception:
        pass
    try:
        await page.wait_for_url(lambda url: "news.google.com" not in url, timeout=wait_ms)
    except Exception:
        pass
    final_url = page.url
    if "news.google.com" in final_url:
        return None
    # 기사 대신 언론사 첫 화면으로 끝난 경우(12/7 edaily.co.kr/)는 실패로 본다
    if re.fullmatch(r"https?://[^/]+/?(index\.\w+)?/?", final_url):
        return None
    return final_url


TARGET_TOTAL = 100  # 본문 추출·Gemini 판정 상한 (2026-12: 80→100, 판정 단계에서 걸러지므로 넉넉히)
MIN_SCORE    = 10   # 이 점수 미만은 제외
MIN_SCORE_THIN = 5  # 후보가 THIN_DAY_POOL건 미만인 날 쓰는 완화 기준
THIN_DAY_POOL  = 30


_KO_PARTICLE = re.compile(r"(으로|에서|에게|까지|부터|이다|이며|하는|한다|했다|은|는|이|가|을|를|에|의|도|로|과|와|만)$")


_CJK_RUN = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]{2,}")


def _issue_tokens(title: str) -> set:
    out = set()
    for w in _sig_words(title):
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", w):
            # 중국어·일본어는 띄어쓰기가 없어 제목 전체가 한 단어가 된다 → 2글자 단위로 쪼갬
            for run in _CJK_RUN.findall(w):
                out.update(run[i:i + 2] for i in range(len(run) - 1))
            continue
        if re.search(r"[가-힣]", w):
            w = _KO_PARTICLE.sub("", w)
        if len(w) >= 2:
            out.add(w)
    return out


_ISSUE_COMMON = {
    "battery", "batteries", "lithium", "ion", "nickel", "cobalt", "recycling", "recycler",
    "recyclers", "plant", "ev", "evs", "electric", "vehicle", "vehicles", "energy", "storage",
    "market", "metals", "mining", "project", "company", "global", "first", "us", "china",
    "배터리", "폐배터리", "이차전지", "2차전지", "재활용", "리튬", "니켈", "코발트", "전기차",
    "사용후배터리", "공장", "사업", "시장", "투자", "확대", "추진", "기업", "한국", "중국", "미국",
}


def _cluster_issues(arts: list, max_per_issue: int = 2) -> list:
    """같은 이슈를 다른 제목으로 쓴 기사들을 묶어 이슈당 상위 max_per_issue건만 남긴다.

    2026-12 추가: 한국 매체는 같은 보도자료도 제목을 제각각 쓴다(경기연구원 보고서 6건이
    후보에 함께 올라간 사례). 점수 높은 순으로 보며, 이미 만든 이슈의 '대표 기사'와
    드문 단어를 3개 이상(숫자 포함이면 2개 이상) 공유할 때만 같은 이슈로 본다.
    드문 단어 = 업계 공통어(_ISSUE_COMMON) 제외, 후보 중 25%(최소 8건) 이하에 등장.
    대표 기사와만 비교하므로 A-B-C 식 연쇄 묶음은 생기지 않는다.
    남는 기사에는 issue_count(같은 이슈 보도 수)를 붙여 Gemini 중요도 판단에 쓴다.
    """
    if not arts:
        return arts
    order = sorted(range(len(arts)), key=lambda i: -arts[i].get("score", 0))
    toks = {i: _issue_tokens(arts[i]["title"]) - _ISSUE_COMMON for i in order}
    df = {}
    for t in toks.values():
        for w in t:
            df[w] = df.get(w, 0) + 1
    lim = max(8, len(arts) // 4)
    rare = {i: {w for w in t if df[w] <= lim} for i, t in toks.items()}
    groups = []          # [대표 index, [구성원...]]
    for i in order:
        for g in groups:
            sh = rare[i] & rare[g[0]]
            if len(sh) >= 3 or (len(sh) >= 2 and any(re.search(r"\d", w) for w in sh)):
                g[1].append(i)
                break
        else:
            groups.append([i, [i]])
    keep = set()
    for rep, members in groups:
        for i in members[:max_per_issue]:
            keep.add(i)
            arts[i]["issue_count"] = len(members)
        for i in members[max_per_issue:]:
            _audit("score", "issue_dup", arts[i], rep=arts[rep]["title"][:60])
    dropped = len(arts) - len(keep)
    if dropped:
        print(f"  이슈 묶기: {dropped}건 제외 (이슈당 최대 {max_per_issue}건)")
    return [a for i, a in enumerate(arts) if i in keep]


_PAGE_JS = r"""() => {
    // 게시일 후보: 메타 태그 → JSON-LD datePublished → <time datetime> 순
    const sel = ['meta[property="article:published_time"]','meta[name="article:published_time"]',
                 'meta[itemprop="datePublished"]','meta[property="og:article:published_time"]',
                 'meta[name="pubdate"]','meta[name="publishdate"]','meta[name="date"]',
                 'meta[name="DC.date.issued"]','meta[name="parsely-pub-date"]','meta[name="sailthru.date"]'];
    let d = '';
    for (const q of sel) { const m = document.querySelector(q); if (m && m.content) { d = m.content; break; } }
    if (!d) {
        for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
            const mm = (s.textContent || '').match(/"datePublished"\s*:\s*"([^"]+)"/);
            if (mm) { d = mm[1]; break; }
        }
    }
    if (!d) { const t = document.querySelector('article time[datetime], time[datetime]'); if (t) d = t.getAttribute('datetime'); }
    const el = document.querySelector('article') || document.querySelector('main') || document.body;
    return {date: d || '', text: el.innerText || '', full: (document.body.innerText || '').slice(0, 6000)};
}"""


async def _page_read(page, url: str, goto: bool = True) -> dict:
    """브라우저로 기사 페이지를 열어 본문과 게시일을 읽는다.
    2026-12-07: Jina(본문 추출 서비스)가 GitHub 서버 IP를 'IP 평판 불량'으로 익명 차단(401)해
    본문을 못 읽는 날이 생겼다. 직접 읽기를 기본으로 하고 Jina는 보조로만 쓴다."""
    try:
        if goto:
            await page.goto(url, wait_until="domcontentloaded", timeout=40000)
        else:
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass
        await page.wait_for_timeout(1500)
        r = await page.evaluate(_PAGE_JS)
        txt = re.split(r"\n(?:Related News|Register to Continue Reading)\n", r.get("text") or "")[0].strip()
        date = (r.get("date") or "").strip()
        if not date:   # 메타 정보가 없으면 화면 글자에서 "입력 2026.11.05" 같은 표기를 찾는다
            m = _KO_STAMP.search(r.get("full") or "")
            if m:
                date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        body = txt[:3000] if len(txt) > 100 else ""
        if body and date:
            body = f"Published Time: {date}\n\n" + body
        return {"body": body, "date": date}
    except Exception as e:
        print(f"  페이지 직접 읽기 실패: {str(e)[:80]}")
        return {"body": "", "date": ""}


async def _page_body(page, url: str) -> str:
    return (await _page_read(page, url))["body"]


MAX_PER_SOURCE = 4


async def enrich_articles(articles):
    for a in articles:
        a["score"] = relevance_score(a)

    # SMM도 점수 기준을 통과해야 함 (알루미늄·철스크랩 등 유입 차단)
    smm = sorted([a for a in articles
                  if "SMM" in a.get("source", "") and a["score"] >= MIN_SCORE + 6],
                 key=lambda x: -x["score"])[:8]

    sk      = ["성일하이텍", "sungeel", "성일"]
    sungeel = [a for a in articles
               if a not in smm and any(k in a["title"].lower() for k in sk)]

    pool = [a for a in articles if a not in smm and a not in sungeel]
    # 기사가 적은 날(주말 등)은 키워드 기준을 낮춰 Gemini가 더 많이 보게 한다.
    # 판정은 Gemini가 하므로, 여기서 과하게 거르면 볼 만한 기사가 빠진다 (2026-12-06 토: 64건 중 10건만 통과)
    min_sc = MIN_SCORE
    if sum(1 for a in pool if a["score"] >= MIN_SCORE) < THIN_DAY_POOL:
        min_sc = MIN_SCORE_THIN
        print(f"  후보가 적어 키워드 기준 완화: {MIN_SCORE}점 → {MIN_SCORE_THIN}점")
    pool = [a for a in pool if a["score"] >= min_sc]
    pool = _cluster_issues(pool)
    # 같은 매체가 본문 추출 자리를 독점하지 않게 매체당 상한 (현지어 검색 추가 후
    # 'Media Nikel Indonesia' 한 곳이 18자리를 차지한 사례). 전문 매체 피드는 제외.
    per_src, capped = {}, []
    for a in pool:
        src = (a.get("source") or "").strip().lower()
        if not a.get("priority") and src:
            per_src[src] = per_src.get(src, 0) + 1
            if per_src[src] > MAX_PER_SOURCE:
                _audit("score", "source_cap", a)
                continue
        capped.append(a)
    if len(capped) < len(pool):
        print(f"  매체당 상한({MAX_PER_SOURCE}건): {len(pool) - len(capped)}건 제외")
    pool = capped
    pool.sort(key=lambda x: (-x["score"],
                             -(x.get("pub_date") or datetime.min).timestamp()))

    remain  = max(0, TARGET_TOTAL - len(smm) - len(sungeel))
    general = pool[:remain]
    targets = smm + sungeel + general
    for a in articles:
        _audit("score", "body_target" if a in targets else
               ("below_min" if a["score"] < MIN_SCORE else "over_target"), a)

    print(f"\n본문추출: SMM{len(smm)}+성일{len(sungeel)}+선별{len(general)}"
          f"={len(targets)}건 ({MIN_SCORE}점 이상 후보 {len(pool)}건)")
    if general:
        print(f"  점수 범위: {general[0]['score']} ~ {general[-1]['score']}")

    browser = None
    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
            page = await browser.new_page()
            await page.set_extra_http_headers({
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})

            ok = sn = 0
            for i, article in enumerate(targets):
                print(f"[{i+1}/{len(targets)}] ({article.get('score', 0):>3}점) "
                      f"{article['title'][:50]}")
                link = article["link"]

                if "news.google.com" not in link:
                    pr   = await _page_read(page, link)
                    body = pr["body"] or fetch_body(link)        # 직접 읽기 실패 시 Jina
                    if pr["date"]:
                        article["page_date"] = pr["date"]
                    if body:
                        article["body"] = body; ok += 1
                        print(f"  OK ({len(body)}자)")
                    else:
                        sn += 1; print("  W 스니펫")
                    continue

                real_url = await get_real_url(page, link)
                if not real_url:
                    # 구글 리다이렉트가 늦는 경우가 잦다 (12/7 테스트 24건 중 6건). 한 번 더, 더 길게 기다린다.
                    real_url = await get_real_url(page, link, wait_ms=20000)
                    if real_url:
                        print("  (재시도로 주소 확인)")
                if not real_url:
                    real_url = _decode_gnews(link)
                    if real_url:
                        print("  (구글 주소 직접 풀기로 확인)")
                        article["_need_goto"] = True
                if real_url:
                    article["real_url"] = real_url
                    # 리다이렉트로 이미 기사 페이지에 와 있으므로 그 자리에서 읽는다
                    pr   = await _page_read(page, real_url, goto=article.pop("_need_goto", False))
                    if not pr["body"]:
                        pr = await _page_read(page, real_url)
                    body = pr["body"] or fetch_body(real_url)    # 직접 읽기 실패 시 Jina
                    if pr["date"]:
                        article["page_date"] = pr["date"]
                    article["body"] = body
                    if body:
                        ok += 1; print(f"  OK {real_url[:55]}")
                    else:
                        sn += 1; print("  W 본문없음")
                else:
                    sn += 1; print("  W 리다이렉트 실패")

            print(f"\n본문결과: 성공{ok} / 스니펫{sn}")
        finally:
            if browser:
                await browser.close()

    return targets


# ============================================================
# Gemini 분석
# ============================================================
# ============================================================
# Gemini 호출 (google-genai SDK)
# ============================================================
# 2026-12 변경: google-generativeai(구 SDK) + gemini-2.5-flash
#   → google-genai + gemini-3.8-flash. 이유:
#   · 2.5 계열은 '기존 사용자 한정·추후 공지 시까지' 제공되는 구형 모델
#   · 응답 형식을 스키마로 강제(2026-12-03 trends 형식 오류 재발 방지)
# 새 모델이 실패(404·권한·한도 초과 등)하면 2.5-flash로 자동 전환한다.
# 무료 등급 한도(AI Studio Rate Limit 화면, 2026-12-03 확인):
#   3.8 Flash 5 RPM·250K TPM·20 RPD / 3.5 Flash-Lite 15 RPM·250K TPM·500 RPD
#   한도는 프로젝트 단위 - BRDB·TRDB가 같이 쓴다(하루 2~4회).
# 2026-12-03 결정: 3.8 Flash는 무료 등급에서 503(서버 혼잡)이 잦아(당일 4회 중 3회)
# 3.5 Flash-Lite를 기본으로 쓴다. 실패 시 3.8 → 2.5 순으로 전환.
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"]

_TAGS = ["원재료 및 시황", "투자 및 M&A", "정책 및 규제",
         "공급망 및 파트너십", "기술 및 공정"]
BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "articles": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title":   {"type": "string"},
                "source":  {"type": "string"},
                "date":    {"type": "string"},
                "link":    {"type": "string"},
                "summary": {"type": "string"},
                "tag":     {"type": "string", "enum": _TAGS},
                "region":  {"type": "string"},
            },
            "required": ["title", "source", "date", "link", "summary", "tag", "region"],
        }},
        "trends": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
            "required": ["title", "body"],
        }},
        "insights": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["articles", "trends", "insights"],
}

_GENAI_CLIENT = None
GEMINI_MODEL_USED = ""


def _gemini_cfg(model: str, schema: dict = None):
    kw = dict(response_mime_type="application/json",
              response_json_schema=schema or BRIEF_SCHEMA)
    if model.startswith("gemini-2."):
        kw["temperature"] = 0.2     # 2.5는 기존 설정 유지
    # Gemini 3 계열은 temperature 기본값(1.0) 유지가 공식 권장
    return genai_types.GenerateContentConfig(**kw)


def _gemini_json(prompt: str, schema: dict = None) -> dict:
    global _GENAI_CLIENT, GEMINI_MODEL_USED
    if _GENAI_CLIENT is None:
        _GENAI_CLIENT = genai.Client(api_key=GEMINI_API_KEY)
    last_err = None
    for model in GEMINI_MODELS:
        for attempt in range(2):
            try:
                if attempt:
                    print("  30초 대기 후 재시도...")
                    time.sleep(30)
                resp = _GENAI_CLIENT.models.generate_content(
                    model=model, contents=prompt, config=_gemini_cfg(model, schema))
                text = (resp.text or "").strip()
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = json.loads(re.sub(r"^```json\s*|\s*```$", "", text))
                served = getattr(resp, "model_version", "") or ""
                GEMINI_MODEL_USED = served or model
                print(f"  Gemini 응답: 요청 {model} / 실제 {served or '미표기'}")
                return data
            except Exception as ex:
                last_err = ex
                msg = str(ex)
                print(f"  Gemini 오류 [{model}] ({attempt+1}/2): {msg[:200]}")
                # 모델 없음·권한 없음은 재시도해도 같음 → 바로 다음 모델
                if any(k in msg for k in ("404", "NOT_FOUND", "403", "PERMISSION_DENIED",
                                          "not found", "not supported")):
                    break
        print(f"  → {model} 포기, 다음 모델로")
    raise Exception(f"Gemini 전 모델 실패: {last_err}")


# ------------------------------------------------------------
# 기사 선별 (2단계)
#   1단계: 후보 전부를 배치로 나눠 Gemini가 한 건씩 판정·요약한다.
#          (점수 0~5, 태그, 서플라이체인 단계, 지역, 한국어 제목, 요약)
#          코드는 점수 1 이하만 버리고 나머지는 모두 웹에 싣는다.
#          웹은 주제별 상위 3건을 펼치고 나머지는 '나머지 N건 보기'에 넣는다.
#   2단계: 점수 높은 기사 요약만 모아 트렌드·시사점을 쓴다.
#   링크·출처·날짜는 Gemini 출력이 아니라 입력 기사에서 가져온다.
# ------------------------------------------------------------
TRIAGE_BATCH = 18      # 1회 호출당 기사 수
TRIAGE_KEEP  = 3       # 업계 중요도 이 점수 이상만 싣는다
REL_KEEP     = 3       # 재활용 사업자 관련도도 이 점수 이상이어야 싣는다
# 2026-12-04: 2점 이상(약 60건) → 중요도·관련도 모두 3점 이상(약 40건)으로 조정.
#   같은 후보로 5개 안을 비교해 고름. 메인 3건은 그대로이고 배경·전망·중복 기사가 빠진다.
#   성일하이텍 직접 언급 기사는 점수와 관계없이 싣는다.
SYNTH_MIN    = 3       # 트렌드·시사점 재료로 쓰는 최소 점수

_STAGES = ["광물·채굴", "제련·중간재", "전구체·양극재·소재", "셀·배터리 제조",
           "전기차·ESS 수요", "사용후배터리·스크랩", "재활용", "정책·거시"]

# 기사의 중심 대상 (주제별 메인 3건이 같은 대상으로 겹치지 않게 하는 데 쓴다)
_FOCUS = ["니켈", "코발트", "리튬", "망간·흑연·기타 소재", "블랙매스·스크랩",
          "재활용 업체", "셀·소재 업체", "제도·규제", "기타"]

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id":       {"type": "integer"},
            "score":    {"type": "integer", "minimum": 0, "maximum": 5},
            "tag":      {"type": "string", "enum": _TAGS},
            "stage":    {"type": "string", "enum": _STAGES},
            "region":   {"type": "string"},
            "title_ko": {"type": "string"},
            "summary":  {"type": "string"},
            "why":      {"type": "string"},
            "rel":      {"type": "integer", "minimum": 0, "maximum": 5},
            "focus":    {"type": "string", "enum": _FOCUS},
        },
        "required": ["id", "score", "tag", "stage", "region", "title_ko", "summary", "why",
                     "rel", "focus"],
    }}},
    "required": ["items"],
}

SYNTH_SCHEMA = {
    "type": "object",
    "properties": {
        "trends": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
            "required": ["title", "body"],
        }},
        "insights": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["trends", "insights"],
}

_INDUSTRY_LENS = """[이 브리프의 독자]
배터리 재활용 업체의 전략·영업·원료 구매 담당자. 특정 회사 한 곳의 관점이 아니라
재활용 업체라면 알아야 할 서플라이체인 전체를 본다.

[서플라이체인 지도 - 기사를 이 중 어디에 놓을지 먼저 판단]
1 광물·채굴: 니켈(인도네시아·필리핀), 코발트(콩고DRC), 리튬(호주·칠레·아르헨티나·짐바브웨·중국 이춘),
  흑연·망간. 광산 생산·인허가·쿼터·광업권.
2 제련·중간재: NPI·MHP·니켈매트·수산화코발트·리튬 정광/염. 인도네시아 HPAL 제련소, 중국 정련소.
3 전구체·양극재·소재: 황산니켈·황산코발트·탄산/수산화리튬 수요처. 에코프로·포스코퓨처엠·엘앤에프·
  중국 전구체 업체. 음극재·전해질 포함.
4 셀·배터리 제조: LG엔솔·SK온·삼성SDI·CATL·BYD·파나소닉 등. 가동·감산·증설·폐쇄는 공정 스크랩
  발생량을 바로 바꾼다.
5 전기차·ESS 수요: 판매량·수주·보조금. 몇 년 뒤 사용후배터리 발생량을 결정한다.
  ESS(특히 LFP 대형 ESS)는 성장 속도가 빨라 중요. 발전소 EPC·시공·계통연계 공사는 무관.
6 사용후배터리·스크랩: 폐배터리 수거·회수 체계, 블랙매스 거래·가격·페이어블, 수출입 규제.
7 재활용: 전처리·습식·건식 업체의 증설·계약·기술·실적. 국내외 경쟁사 동향 전부.
8 정책·거시: 각국 제도(美 IRA·OBBBA·FEOC, EU 배터리법·배터리여권·CRMA·블랙매스 유해폐기물 분류,
  中 수출통제·재활용 규범, 韓 사용후배터리법, 인니 RKAB·광물 수출금지, 印 EPR), 환율·관세.

[메탈별로 시장을 움직이는 신호 - 이런 기사는 짧아도 중요]
- 니켈: 인도네시아 RKAB 쿼터·광석 수급·로열티, NPI/MHP 가격과 할인율, LME 재고, 필리핀 광석 수출,
  HPAL 신규 가동·사고.
- 코발트: DRC 수출 중단/쿼터, 수산화코발트 페이어블, 중국 코발트염 가격, 미국·EU 비축.
- 리튬: 광저우선물거래소(GFEX) 탄산리튬 선물, 이춘 레피돌라이트 광산 인허가, 칠레·아르헨티나
  염호 정책, 호주 광산 감산/재가동, 짐바브웨 정광 수출 규제.
- 흑연·망간: 중국 수출통제, 대체 공급원 확보.
- 블랙매스: 페이어블(%)·가격, 국가 간 이동 규제(바젤협약·EU 분류), 원료 확보 경쟁.

[현지어 기사] 인도네시아어·중국어·일본어·독일어 등 현지 매체 기사는 영어권보다 먼저 나오는
경우가 많다. 언어 때문에 점수를 깎지 말 것."""

_TRIAGE_RULES = """[점수 기준 0~5 - 독자가 오늘 이걸 몰랐다면 손해인가]
5 = 시장·원료·규제를 바로 움직이는 사건. 예: 수출금지·쿼터 확정, 주요 셀·재활용 공장 가동/폐쇄,
    대형 원료 장기계약·M&A, 메탈 가격 급변과 그 원인.
4 = 서플라이체인 주요 플레이어의 구체적 움직임(금액·물량·일정이 있음), 법령 시행·개정 확정.
3 = 의미 있는 업계 동향. 수치가 있는 시장 통계, 중견 업체의 증설·계약, 제도 논의 진행.
2 = 배경 정보. 맥락은 있으나 새 사실이 적음. 계획·검토 단계, 인터뷰, 전망 기사.
1 = 배터리 밸류체인과 연결이 약함. 단순 신차·충전소·주가·증권 리포트·IR·ETF·홍보성 배포.
0 = 무관(LNG·석유·태양전지·반도체·디스플레이·스마트폰, 다른 금속만 다룸) 또는
    본문 기준 발표일이 14일 이상 지난 재탕 기사.
- "같은 이슈 보도 N건"이 붙은 기사는 여러 매체가 다룬 이슈라는 뜻. 판단에 참고.
- 본문이 없거나 깨져 있으면(접속 차단·광고·로그인 화면) 제목과 출처만으로 판정할 것.
  본문을 못 읽었다는 이유로 0~1점을 주지 말 것. 이때 summary는 제목에서 확인되는 사실만 한 문장.
- 이 목록 안에서 같은 사건을 다룬 기사가 여러 건이면, 정보가 가장 풍부한 1건만 제 점수를 주고
  나머지는 2점으로 낮출 것(접힌 목록으로 간다). why에 "id=N과 같은 사건"이라고 적을 것.
  한국어판과 영어판이 관점·수치가 다르면 둘 다 제 점수 가능.
- '재활용'이라는 단어가 없어도 위 지도 1~8단계의 실제 움직임이면 3점 이상이 될 수 있음.

[태그 - 반드시 하나]
- 원재료 및 시황: 가격·수급·재고·생산량이 기사의 핵심
- 정책 및 규제: 법령·행정조치·수출입 제한·인허가가 핵심 (가격이 나와도 제도가 주제면 여기)
- 공급망 및 파트너십: 계약·MOU·JV·공급 개시·수주
- 투자 및 M&A: 지분 인수·자금 조달·증설 투자 결정
- 기술 및 공정: 신공법·수율·설비·소재 개발
  ※ 수주·계약은 공급망. 자금 조달은 투자. 시장 통계는 정책이 아님.

[title_ko] 원문 제목을 자연스러운 한국어 헤드라인으로. 한국어 기사는 원제목 그대로.

[summary - 가장 신경 쓸 부분]
- 2~3문장. 누가·무엇을·얼마나·언제를 본문에서 찾아 넣을 것. 기관명·기업명·금액·물량·%·날짜.
- 본문에 없는 숫자를 만들지 말 것. 본문이 짧으면 있는 만큼만 쓰고 추측하지 말 것.
- 계획≠실행, MOU≠계약, 검토≠확정을 구분해서 쓸 것.
- 마지막 문장은 가능하면 재활용·원료 관점의 의미(어느 메탈·어느 단계에 영향인지) 한 줄.
  억지 연결이 되면 쓰지 말 것.

[why] 점수를 그렇게 준 이유 한 줄 (내부 점검용).

[rel 0~5 - 재활용 사업자 관련도. score(업계 중요도)와 별개로 매길 것]
독자 회사의 사업 구조: 블랙매스·공정 스크랩을 사서(지불률은 니켈·코발트 기준이지만 리튬 가치가
포함된 가격) 습식으로 황산니켈·황산코발트·탄산리튬을 만들어 판다. 판매가는 메탈 시세 연동.
거점은 한국(본사), 미국 인디애나, 헝가리, 폴란드, 인도, 말레이시아. 고객은 셀·양극재·전구체 업체.
5 = 이 사업의 돈에 바로 닿는 것: 황산니켈·황산코발트·탄산리튬 가격·수급의 큰 변화와 그 원인,
    블랙매스·스크랩 지불률·수급·수출입 규제, 위 거점 국가의 재활용·폐기물·배터리 규제,
    주요 재활용 경쟁사의 증설·M&A·철수, 셀·소재 고객사의 감산·증설·공장 이전(스크랩 발생량 변화)
4 = 위 항목과 연결되지만 영향이 간접적이거나 작은 것
3 = 서플라이체인 인접 단계(광산·제련 신규 프로젝트, 전구체·양극재 업황)
2 = 배경 지식 수준
0~1 = 이 사업과 거의 무관
- 성일하이텍(SungEel)이 직접 언급되면 무조건 5.

[focus] 기사의 중심 대상 하나.

[region] 한국|중국|미국|EU|일본|인도네시아|인도|호주|남미|아프리카|동남아|글로벌 중 하나.

모든 id에 대해 빠짐없이 한 건씩 판정할 것. 텍스트는 모두 한국어."""


def _fmt_triage(i, a):
    ic   = a.get("issue_count", 1)
    line = (f"[id={i}] [{a.get('lang','').upper()}] {a['title']}\n"
            f"   출처:{a.get('source','불명')} | 날짜:{a.get('pub','')}"
            + (f" | 같은 이슈 보도 {ic}건" if ic > 1 else ""))
    body = a.get("body", "") or a.get("snippet", "")
    if body:
        line += f"\n   [본문]: {body[:1300]}"
    return line


def _art_date(a) -> str:
    pd = a.get("pub_date")
    if pd:
        return (pd + timedelta(hours=9)).strftime("%Y-%m-%d")
    return str(a.get("pub", ""))[:10]


def _triage(articles: list) -> list:
    """후보 전부를 배치로 판정. 반환: 입력 기사에 판정 결과를 붙인 목록."""
    out = []
    batches = [articles[k:k + TRIAGE_BATCH] for k in range(0, len(articles), TRIAGE_BATCH)]
    for bi, batch in enumerate(batches):
        if bi:
            time.sleep(4)          # 분당 요청 한도 여유
        listing = "\n\n".join(_fmt_triage(i, a) for i, a in enumerate(batch))
        prompt  = (f"당신은 배터리 재활용 산업 전문 시니어 애널리스트입니다. JSON만 출력하세요.\n\n"
                   f"{_INDUSTRY_LENS}\n\n{_TRIAGE_RULES}\n\n"
                   f"[판정할 기사 {len(batch)}건]\n{listing}")
        print(f"  판정 배치 {bi+1}/{len(batches)} ({len(batch)}건)")
        try:
            res = _gemini_json(prompt, TRIAGE_SCHEMA)
        except Exception as ex:
            print(f"  W 배치 {bi+1} 판정 실패: {ex} - 이 배치 기사는 원문 제목으로 싣는다")
            res = {"items": []}
        got = {}
        for it in (res.get("items") or []) if isinstance(res, dict) else []:
            if isinstance(it, dict) and isinstance(it.get("id"), int):
                got.setdefault(it["id"], it)
        for i, a in enumerate(batch):
            it = got.get(i)
            if it is None:
                # 판정이 빠진 기사도 버리지 않는다 (놓치는 기사 없게). 맨 뒤로 간다.
                a["_t"] = {"score": TRIAGE_KEEP, "rel": REL_KEEP,
                           "tag": "원재료 및 시황", "stage": "정책·거시",
                           "region": "", "title_ko": a["title"],
                           "summary": (a.get("snippet") or "")[:300], "why": "판정 누락",
                           "missing": True}
                _audit("triage", "missing", a)
            else:
                a["_t"] = it
            out.append(a)
    return out


def _synthesize(kept: list, price_data, usd_cny) -> dict:
    today = now_kst().strftime("%Y년 %m월 %d일")
    mat   = [a for a in kept if a["_t"]["score"] >= SYNTH_MIN] or kept[:15]
    mat   = sorted(mat, key=lambda a: -a["_t"]["score"])[:30]
    lines = "\n".join(
        f"- ({a['_t']['score']}점|{a['_t']['tag']}|{a['_t']['stage']}|{a['_t'].get('region','')}) "
        f"{a['_t']['title_ko']} [{a.get('source','')}]\n  {a['_t']['summary']}"
        for a in mat)

    if price_data:
        spreads   = compute_spreads(price_data)
        price_sec = f"[당일 SMM 시세]\n{format_price_for_prompt(price_data, usd_cny, spreads)}\n"
        guide = """[시사점 4~6개]
① 시세 종합 (1개, 필수): 탄산리튬·니켈·코발트 스프레드를 묶어 원료 매입/제품 판매 관점. 수치 인용.
② 기사 기반 (2~4개, 필수): 오늘 기사에서 직접 도출. 서플라이체인 어느 단계의 변화인지 밝힐 것.
③ 해외 거점 연계 (실제 연결될 때만): 미국·헝가리·폴란드·인도·말레이시아 배터리 산업과
   오늘 기사가 직접 연결될 때만. 억지 연결 금지. 없으면 ②를 하나 더.
④ 단기 모멘텀 (1개, 필수, 마지막): 향후 1~2주 전망 한 문장.
[금지] 시세 관련 2개 이상. 근거 없는 추측. 매일 반복되는 일반론."""
    else:
        price_sec, guide = "", "[시사점 3~5개] 오늘 기사에서 직접 도출. 근거 없는 추측·일반론 금지."

    prompt = f"""당신은 배터리 재활용 산업 전문 시니어 애널리스트입니다. JSON만 출력하세요.

오늘: {today}
{_INDUSTRY_LENS}

{price_sec}
[오늘 판정된 주요 기사 요약]
{lines}

[트렌드 2~3개] 여러 기사에 걸쳐 실제로 흐름이 보인 것만. 억지로 3개 채우지 말 것.
기사 수치·정책명을 직접 인용. 서플라이체인의 서로 다른 단계가 함께 움직이면 그 연결을 짚을 것.
발전소 EPC·충전 인프라·신차 출시·수소·태양광은 트렌드로 쓰지 말 것.
{guide}
모든 텍스트 한국어. 위 요약에 없는 사실·숫자를 만들지 말 것.
기사끼리의 인과관계("이 여파로", "이에 따라")는 요약에 그 연결이 적혀 있을 때만 쓸 것.
서로 다른 기사를 나란히 놓을 때는 "한편", "같은 기간" 등으로 병렬로만 연결할 것."""
    try:
        return _gemini_json(prompt, SYNTH_SCHEMA)
    except Exception as ex:
        print(f"  W 트렌드·시사점 생성 실패: {ex}")
        return {"trends": [], "insights": []}


DEDUP_SCHEMA = {
    "type": "object",
    "properties": {
        "groups":  {"type": "array", "items": {
            "type": "object",
            "properties": {"ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["ids"]}},
        "repeats": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "reason": {"type": "string"}},
            "required": ["id", "reason"]}},
    },
    "required": ["groups", "repeats"],
}


_ROUNDUP_RE = re.compile(
    r"午评|早评|收评|晨报|日报|周报|周评|daily review|weekly review|morning (comment|brief)|"
    r"market (summary|wrap|review)|metals? (show|mixed|market)|시황 (종합|정리)|주간 (시황|리뷰)",
    re.I)


WEB_HEAD_N = 3   # 웹에서 주제별로 펼쳐 보이는 메인 기사 수 (build_web과 같게)


def _diversify_heads(kept: list) -> list:
    """주제별 메인 3건이 같은 대상(예: 탄산리튬 가격 기사 2건)으로 겹치지 않게 순서를 조정.
    같은 대상의 차순위 기사는 메인 뒤(접힌 목록 맨 앞)로 미룬다. 기사는 빠지지 않는다.
    성일 직접 언급 기사(rel 5 + 제목에 성일)는 조정하지 않는다."""
    out, by_tag = [], {}
    for a in kept:
        by_tag.setdefault(a["_t"]["tag"], []).append(a)
    for tag, arts in by_tag.items():
        head, rest, used = [], [], set()
        for a in arts:
            f = a["_t"].get("focus") or "기타"
            if len(head) < WEB_HEAD_N and (f not in used or f == "기타" or a["_t"].get("sungeel")):
                head.append(a); used.add(f)
            else:
                rest.append(a)
        # 대상이 다양하지 않아 메인이 3건이 안 되면 차순위로 채운다
        while len(head) < WEB_HEAD_N and rest:
            head.append(rest.pop(0))
        out += head + rest
    return out


STALE_DAYS = 5   # 기사 작성일이 실행 시점보다 이만큼 이전이면 싣지 않는다

# 기사가 아닌 사진·영상 페이지. 언론사마다 주소 형태가 달라 넓게 잡는다
# (전자신문 tools/image_popup, 이투데이 view_photo.php 등 - 2026-12 실제 유입 사례)
_NON_ARTICLE_URL = re.compile(
    r"image_?popup|view_?photo|photo_?view|photo_?news|photonews|/photos?/|photo\.(php|html?)|"
    r"/gallery/|gallery\.(php|html?)|/slideshow/|/video/|/vod/|/tools/|"
    # 리다이렉트가 오류 페이지나 엉뚱한 사이트로 끝난 경우 (12/7 netfu.co.kr/error/403.html, imdb.com)
    r"/error/|/40[34](\.html?)?$|imdb\.com", re.I)
_JINA_PUB = re.compile(r"^Published Time:\s*(\S+)", re.M)
# 한국 언론사 본문의 입력·등록일 표기 (예: "입력 2026.11.05 10:21", "기사입력 2026-11-05", "등록 2026년 11월 5일")
_KO_STAMP = re.compile(r"(?:기사)?(?:입력|등록|승인|작성|게재|발행)(?:일|시간)?\s*[:：]?\s*"
                       r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_URL_DATE = [re.compile(r"/(20\d{2})[/-](0[1-9]|1[0-2])[/-](0[1-9]|[12]\d|3[01])(?:/|$)"),
             re.compile(r"/(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{0,9}(?:[/?.]|$)")]


def _written_date(a) -> datetime | None:
    """기사 실제 작성일 추정. 구글 뉴스 날짜는 '구글이 다시 잡은 날'이라 오래된 기사가 새것처럼 들어온다.
    1) 본문 추출(Jina)의 Published Time  2) 기사 주소에 든 날짜. 못 찾으면 None."""
    pdte = a.get("page_date") or ""
    if pdte:
        mm = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})", pdte)
        if mm:
            try:
                return datetime(int(mm.group(1)), int(mm.group(2)), int(mm.group(3)))
            except ValueError:
                pass
    m = _JINA_PUB.search(a.get("body") or "")
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            pass
    m = _KO_STAMP.search(a.get("body") or "")
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    url = a.get("real_url") or a.get("link") or ""
    if "news.google.com" not in url:
        for rx in _URL_DATE:
            m = rx.search(url)
            if m:
                try:
                    return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    pass
    return None


def drop_stale(articles: list) -> list:
    """작성일이 오래된 기사, 기사가 아닌 페이지(사진 팝업 등)를 판정 전에 뺀다. 성일 언급은 예외."""
    lim = RUN_STARTED_UTC - timedelta(days=STALE_DAYS)
    out, n_old, n_page = [], 0, 0
    for a in articles:
        if any(k in a["title"].lower() for k in ("성일하이텍", "sungeel")) and not \
           _NON_ARTICLE_URL.search(a.get("real_url") or a.get("link") or ""):
            out.append(a); continue
        u = a.get("real_url") or a.get("link") or ""
        m = re.search(r"etoday\.co\.kr/view_photo\.php\?idxno=(\d+)", u)
        if m:   # 이투데이 사진 페이지는 같은 번호의 기사 주소로 바꿔 살린다
            a["real_url"] = f"https://www.etoday.co.kr/news/view/{m.group(1)}"
        elif _NON_ARTICLE_URL.search(u):
            n_page += 1; _audit("stale", "not_article", a); continue
        wd = _written_date(a)
        if wd and wd < lim:
            n_old += 1; _audit("stale", "old", a, written=wd.strftime("%Y-%m-%d")); continue
        out.append(a)
    if n_old or n_page:
        print(f"  오래된 기사 {n_old}건, 기사 아닌 페이지 {n_page}건 제외 (작성일 {STALE_DAYS}일 초과)")
    return out


def drop_no_body(articles: list) -> list:
    """본문을 못 읽은 기사는 싣지 않는다 (2026-12-07 결정).
    구글 뉴스 요약 칸에는 제목·매체명만 있어, 본문 없이는 제목만 보고 판정·요약하게 되고
    작성일도 확인할 수 없다. 성일 언급 기사는 예외. 빠진 제목은 점검 기록에 남긴다."""
    out, n = [], 0
    for a in articles:
        if (a.get("body") or "").strip() or any(k in a["title"].lower() for k in ("성일하이텍", "sungeel")):
            out.append(a)
        else:
            n += 1; _audit("stale", "no_body", a)
    if n:
        print(f"  본문을 못 읽은 기사 {n}건 제외")
    return out


def _flag_repeats_by_title(kept: list, recent: list):
    """최근 브리프 제목과 핵심 단어가 겹치면 이전 보도 반복으로 표시 (Gemini 판정 보완).
    시황 기사는 매일 같은 단어(탄산리튬·선물 등)를 쓰므로 숫자까지 겹칠 때만 반복으로 본다."""
    if not recent:
        return
    def _bg(t):
        t = re.sub(r"[^가-힣a-z0-9%]", "", (t or "").lower())
        return {t[i:i + 2] for i in range(len(t) - 1)}
    prev = []
    for r in recent[-150:]:
        tk = {t for t in _issue_tokens(r.get("title", "")) if t.lower() not in _ISSUE_COMMON}
        prev.append((tk, r.get("title", ""), _bg(r.get("title", ""))))
    n = 0
    for a in kept:
        t = a["_t"]
        if t.get("repeat") or t.get("sungeel"):
            continue
        mine = set()
        for title in (t.get("title_ko") or "", a["title"]):
            mine |= {x for x in _issue_tokens(title) if x.lower() not in _ISSUE_COMMON}
        mbg = _bg(t.get("title_ko") or "")
        for tk, ptitle, pbg in prev:
            sh = mine & tk
            # 한국어 제목 글자 유사도 (띄어쓰기·조사 차이에 강함). 시황 기사는 매일 비슷하므로 제외.
            sim = len(mbg & pbg) / max(1, len(mbg | pbg))
            # 연도(2027년 등)는 여러 기사에 흔하므로 '숫자 일치'로 치지 않는다
            has_num = any(re.search(r"\d", x) and not re.fullmatch(r"(19|20)\d{2}(년)?", x) for x in sh)
            if (has_num and len(sh) >= 2) or (t.get("tag") != "원재료 및 시황" and
                                               (len(sh) >= 3 or sim >= 0.35)):
                t["repeat"] = True; n += 1
                _audit("dedup2", "repeat_title", a, prev=ptitle[:80], shared=sorted(sh))
                break
    if n:
        print(f"  제목 비교로 이전 보도 반복 {n}건 추가 확인")


def _region_ok(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    return not a or not b or a == b or "글로벌" in (a, b)


def _dedup(kept: list, recent: list) -> list:
    """배치를 넘나드는 같은 사건 묶기 + 이전 브리프와 같은 사건 표시.

    배치별 판정은 다른 배치의 기사를 못 보므로, 언어가 다른 같은 사건
    (예: 코솔러스 한국어·영어 기사)이 둘 다 실렸다. 판정이 끝난 뒤
    한국어 제목·요약만 모아 한 번 더 묻는다.
      groups : 같은 사건 → 대표 1건만 카드로, 나머지는 '관련 보도' 링크로 붙인다.
      repeats: 이전 브리프에 실린 사건과 같고 새 사실이 없음 → 점수 2로 낮춰 접힌 목록으로.
    """
    if len(kept) < 2:
        return kept
    listing = "\n".join(f"[id={i}] {a['_t']['title_ko']} ({a.get('source','')}) - "
                        f"{a['_t']['summary'][:160]}" for i, a in enumerate(kept))
    prev = "\n".join(f"- {r['title']}" for r in recent[-60:]) or "없음"
    prompt = f"""배터리 산업 뉴스 편집자입니다. JSON만 출력하세요.

[오늘 기사]
{listing}

[최근 며칠 브리프에 이미 실린 기사 제목]
{prev}

1) groups: 오늘 기사 중 같은 사건(같은 회사의 같은 발표, 같은 정책 결정, 같은 보고서)을 다룬
   기사끼리 id를 묶을 것. 언어·매체가 달라도 같은 사건이면 묶음. 2건 이상인 묶음만.
   같은 주제라도 사건이 다르면(예: 니켈 쿼터 발표 vs 니켈 기준가 발표) 묶지 말 것.
   같은 기관의 같은 보고서·발표를 다룬 기사는 제목 각도가 달라도 반드시 한 묶음으로 묶을 것
   (예: 같은 연구원 보고서를 인용한 기사 6건 → 1묶음).
   같은 조사·통계(같은 % 수치, 같은 물량 추정)를 인용하면 제목 표현이 달라도 같은 사건으로 묶을 것
   (예: "폐배터리 43% 행방 묘연"과 "폐배터리 670만t 행방불명"이 같은 보고서를 인용하면 1묶음).
   여러 금속·여러 품목을 함께 다루는 시황 종합 기사(일일·주간 리뷰, 午评·早评·收评,
   Daily/Weekly Review, 금속 시황 정리)는 어떤 묶음에도 넣지 말 것.
2) repeats: 이미 실린 기사와 같은 사건을 다룬 오늘 기사의 id. 매체·언어·제목 표현이 달라도
   같은 회사의 같은 발표·같은 출하·같은 계약·같은 보고서면 같은 사건이다.
   (예: 어제 "삼성SDI, 美서 LFP ESS 첫 출하"가 실렸으면 오늘 다른 매체의 "삼성SDI SBB 2.0 미국 출하"도 repeats)
   예외: 이미 실린 내용에 없던 새 수치·새 결정·다음 단계 진행이 기사의 중심이면 넣지 말 것.
   repeats는 삭제가 아니라 접힌 목록으로 내리는 것이므로, 애매하면 넣을 것."""
    try:
        res = _gemini_json(prompt, DEDUP_SCHEMA)
    except Exception as ex:
        print(f"  W 중복 정리 실패: {ex} - 건너뜀")
        return kept
    # 시황 종합 기사는 묶지 않는다 (프롬프트 지시를 어겨도 코드에서 한 번 더 막음)
    roundup = {i for i, a in enumerate(kept) if _ROUNDUP_RE.search(a["title"])}
    drop = set()
    for g in (res.get("groups") or []):
        ids = sorted({i for i in (g.get("ids") or []) if isinstance(i, int) and 0 <= i < len(kept)}
                     - drop - roundup)
        if len(ids) < 2:
            continue
        # 대표: 점수 → 같은 이슈 보도 수 → 요약 길이
        ids.sort(key=lambda i: (-kept[i]["_t"]["score"], -kept[i].get("issue_count", 1),
                                -len(kept[i]["_t"].get("summary", ""))))
        lead = kept[ids[0]]
        # 오묶음 방지: 지역이 다르면 같은 사건으로 보지 않는다
        # (2026-12-03 테스트에서 한국 코솔러스 기사가 인도 Nupur 기사에 묶인 사례)
        lr = lead["_t"].get("region", "")
        ids = [ids[0]] + [i for i in ids[1:]
                          if _region_ok(lr, kept[i]["_t"].get("region", ""))]
        if len(ids) < 2:
            continue
        lead.setdefault("_also", [])
        for i in ids[1:]:
            o = kept[i]
            lead["_also"].append({"source": o.get("source", ""),
                                  "link": o.get("real_url") or o.get("link", "")})
            lead["_also"] += o.get("_also", [])
            lead["_t"]["score"] = max(lead["_t"]["score"], o["_t"]["score"])
            drop.add(i)
            _audit("dedup2", "merged_into", o, lead=lead["title"])
    for r in (res.get("repeats") or []):
        i = r.get("id")
        if isinstance(i, int) and 0 <= i < len(kept) and i not in drop:
            kept[i]["_t"]["score"] = min(kept[i]["_t"]["score"], TRIAGE_KEEP)
            kept[i]["_t"]["repeat"] = True
            _audit("dedup2", "repeat", kept[i], why=r.get("reason", ""))
    out = [a for i, a in enumerate(kept) if i not in drop]
    n_rep = sum(1 for a in out if a["_t"].get("repeat"))
    print(f"  중복 정리: 같은 사건 {len(drop)}건 통합, 이전 보도 반복 {n_rep}건 접기")
    return out


def analyze(articles, price_data: dict = None, usd_cny: float = 7.25, sent: dict = None):
    sent = sent or {"links": {}, "titles": {}, "recent": []}
    articles = drop_already_sent(list(articles), sent)
    articles = drop_stale(articles)
    articles = drop_no_body(articles)
    print(f"\n[Gemini 판정] 후보 {len(articles)}건")
    judged = _triage(articles)

    sk = ("성일하이텍", "sungeel")
    kept = []
    for a in judged:
        t = a["_t"]
        if any(k in a["title"].lower() for k in sk):
            t["score"] = max(t["score"], 4)          # 성일 관련은 항상 싣고
            t["rel"] = 5                             # 메인 3건 우선순위도 최상
            t["sungeel"] = True
        _audit("triage", f"score{t['score']}", a, tag=t.get("tag"), chain=t.get("stage"),
               why=t.get("why", ""), rel=t.get("rel"), focus=t.get("focus"),
               title_ko=t.get("title_ko"), sungeel=bool(t.get("sungeel")),
               written=(lambda d: d.strftime("%Y-%m-%d") if d else "")(_written_date(a)),
               url=a.get("real_url") or a.get("link", ""))
        if t.get("sungeel") or (t["score"] >= TRIAGE_KEEP and int(t.get("rel") or 0) >= REL_KEEP):
            kept.append(a)

    time.sleep(4)
    kept = _dedup(kept, sent.get("recent", []))
    _flag_repeats_by_title(kept, sent.get("recent", []))
    # 이전 브리프와 같은 사건(새 사실 없음)은 싣지 않는다. 성일 언급 기사는 예외.
    n_rep = sum(1 for a in kept if a["_t"].get("repeat") and not a["_t"].get("sungeel"))
    kept  = [a for a in kept if not a["_t"].get("repeat") or a["_t"].get("sungeel")]

    tag_rank = {t: i for i, t in enumerate(TAG_ORDER)}
    # 주제 안 순서: 재활용 사업자 관련도 → 업계 중요도 → 보도 매체 수 → 최신순
    kept.sort(key=lambda a: (tag_rank.get(a["_t"]["tag"], 99),
                             a["_t"].get("missing", False),
                             a["_t"].get("repeat", False),
                             not a["_t"].get("sungeel", False),
                             -int(a["_t"].get("rel") or 0),
                             -a["_t"]["score"],
                             -(a.get("issue_count", 1) + len(a.get("_also", []))),
                             -(a.get("pub_date") or datetime.min).timestamp()))
    kept = _diversify_heads(kept)
    print(f"  판정 결과: {len(judged)}건 중 {len(kept)}건 게재 "
          f"(중요도 {TRIAGE_KEEP}·관련도 {REL_KEEP} 미만 제외, 이전 보도 반복 {n_rep}건 제외)")

    syn = _synthesize(kept, price_data, usd_cny) if kept else {"trends": [], "insights": []}

    arts = [{
        "title":   a["_t"].get("title_ko") or a["title"],
        "source":  a.get("source", ""),
        "date":    _art_date(a),
        "link":    a.get("real_url") or a.get("link", ""),
        "summary": a["_t"].get("summary", ""),
        "tag":     a["_t"].get("tag", "원재료 및 시황"),
        "region":  a["_t"].get("region", ""),
        "stage":   a["_t"].get("stage", ""),
        "score":   a["_t"].get("score", 0),
        "rel":     a["_t"].get("rel", 0),
        "orig_title": a["title"],
        "repeat":  bool(a["_t"].get("repeat")),
        "also":    a.get("_also", []),
    } for a in kept]
    return {"articles": arts,
            "trends":   (syn or {}).get("trends", []) if isinstance(syn, dict) else [],
            "insights": (syn or {}).get("insights", []) if isinstance(syn, dict) else []}

# ============================================================
# 웹 페이지 생성
# ============================================================
TAG_ORDER = ["원재료 및 시황", "공급망 및 파트너십", "투자 및 M&A",
             "정책 및 규제", "기술 및 공정"]

_WEB_CSS = """
  :root{
    --font:'Pretendard Variable',Pretendard,-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic','Noto Sans KR',sans-serif;
    --ink:#0e1b2e; --ink-2:#3d4c61; --ink-3:#6b7a8f;
    --bg:#e9eff6;
    --glass:rgba(255,255,255,.28); --glass-strong:rgba(255,255,255,.50);
    --edge:rgba(255,255,255,.85); --line:rgba(15,39,68,.08);
    --shadow:0 1px 0 rgba(255,255,255,.95) inset,0 -1px 0 rgba(255,255,255,.4) inset,0 0 0 1px rgba(255,255,255,.22) inset,0 0 28px rgba(255,255,255,.28) inset,0 18px 44px -16px rgba(16,42,84,.34);
    --sheen:rgba(255,255,255,.55);
    --accent:#1f5fe0; --accent-ink:#fff; --accent-soft:rgba(31,95,224,.11);
    --up:#cf322a; --up-soft:rgba(207,50,42,.11);
    --down:#2260d8; --down-soft:rgba(34,96,216,.11);
    --ok:#0c7a5c; --ok-soft:rgba(12,122,92,.12);
    --warn:#9a5a00; --warn-soft:rgba(217,150,20,.17);
    --chip-bg:rgba(110,125,150,.10); --sticky:rgba(255,255,255,.02);
    --field-a:rgba(40,110,255,.72); --field-b:rgba(30,208,184,.62); --field-c:rgba(255,160,100,.58); --field-d:rgba(120,170,255,.55);
    --r-lg:22px; --r-md:16px;
  }
  @media (prefers-color-scheme:dark){
    :root{
      --ink:#e8eef7; --ink-2:#b4c1d3; --ink-3:#8494a9;
      --bg:#070d18;
      --glass:rgba(255,255,255,.08); --glass-strong:rgba(20,30,50,.50);
      --edge:rgba(255,255,255,.22); --line:rgba(255,255,255,.08);
      --shadow:0 1px 0 rgba(255,255,255,.22) inset,0 0 0 1px rgba(255,255,255,.05) inset,0 0 28px rgba(255,255,255,.05) inset,0 20px 50px -18px rgba(0,0,0,.75);
      --sheen:rgba(255,255,255,.14);
      --accent:#6ea0ff; --accent-ink:#071226; --accent-soft:rgba(110,160,255,.17);
      --up:#ff8279; --up-soft:rgba(255,130,121,.16);
      --down:#80b2ff; --down-soft:rgba(128,178,255,.16);
      --ok:#4fd1a5; --ok-soft:rgba(79,209,165,.15);
      --warn:#f0b34a; --warn-soft:rgba(240,179,74,.16);
      --chip-bg:rgba(255,255,255,.06); --sticky:rgba(255,255,255,.02);
      --field-a:rgba(50,100,255,.62); --field-b:rgba(20,190,170,.46); --field-c:rgba(230,120,70,.36); --field-d:rgba(70,120,255,.40);
    }
  }
  *{box-sizing:border-box}
  html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
  body{margin:0;min-height:100vh;background:var(--bg);color:var(--ink);
       font-family:var(--font);font-size:15px;line-height:1.6;letter-spacing:-.01em;
       -webkit-font-smoothing:antialiased;overflow-x:hidden;
       word-break:keep-all;overflow-wrap:break-word;text-wrap:pretty}
  body::before{content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;
       background:radial-gradient(30vmax 30vmax at 10% 14%,var(--field-a),transparent 68%),
                  radial-gradient(28vmax 28vmax at 90% 34%,var(--field-b),transparent 68%),
                  radial-gradient(30vmax 30vmax at 22% 88%,var(--field-c),transparent 68%),
                  radial-gradient(24vmax 24vmax at 74% 82%,var(--field-d),transparent 68%)}
  a{color:inherit;text-decoration:none}
  :focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:8px}
  .wrap{max-width:880px;margin:0 auto;padding:0 20px 72px}
  .wrap.narrow{max-width:560px}

  /* ---- 유리 표면 ---- */
  .glass{position:relative;background:var(--glass);
         -webkit-backdrop-filter:blur(34px) saturate(220%) brightness(1.06);backdrop-filter:blur(34px) saturate(220%) brightness(1.06);
         border:1px solid var(--edge);box-shadow:var(--shadow)}
  .glass::before,.panel::before{content:"";position:absolute;inset:0;z-index:-1;border-radius:inherit;pointer-events:none;
         background:linear-gradient(152deg,var(--sheen),transparent 34%,transparent 70%,var(--sheen))}
  .panel{position:relative;background:var(--glass-strong);
         -webkit-backdrop-filter:blur(28px) saturate(200%) brightness(1.05);backdrop-filter:blur(28px) saturate(200%) brightness(1.05);
         border:1px solid var(--edge);box-shadow:var(--shadow);border-radius:var(--r-lg)}
  @supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){
    .glass{background:var(--glass-strong)}
  }
  @media (prefers-reduced-transparency:reduce){
    .glass,.panel{-webkit-backdrop-filter:none;backdrop-filter:none;background:var(--glass-strong)}
    .glass::before,.panel::before{display:none}
  }

  /* ---- 상단 바 ---- */
  .top{position:sticky;top:12px;z-index:20;max-width:880px;width:calc(100% - 24px);
       margin:12px auto 0;display:flex;align-items:center;gap:10px;
       padding:7px 8px 7px 20px;border-radius:999px}
  .brand{font-weight:800;font-size:15px;letter-spacing:.03em;flex:none}
  .jump{display:flex;flex:1;min-width:0;justify-content:flex-end;gap:2px;
        overflow-x:auto;scrollbar-width:none}
  .jump::-webkit-scrollbar{display:none}
  .jump a,.arch{padding:8px 14px;border-radius:999px;font-size:13px;font-weight:650;
        color:var(--ink-2);white-space:nowrap;transition:background .2s,color .2s}
  .jump a:hover{background:var(--accent-soft);color:var(--accent)}
  .arch{flex:none;background:var(--accent);color:var(--accent-ink)}
  .arch:hover{filter:brightness(1.1)}

  /* ---- 머리말 ---- */
  .hero{max-width:880px;margin:0 auto;padding:52px 20px 4px}
  .hero h1{margin:0;font-size:clamp(34px,7.4vw,60px);line-height:1.04;
           font-weight:800;letter-spacing:-.045em}
  .hero .date{margin:16px 0 0;color:var(--ink-3);font-size:14px;font-weight:500}
  .wx{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px}
  .chip{display:inline-flex;align-items:baseline;gap:8px;padding:8px 15px;
        border-radius:999px;font-size:13px;color:var(--ink-2)}
  .chip b{color:var(--ink);font-weight:700}
  .chip i{font-style:normal;color:var(--ink-3)}
  .chip .t{font-weight:650;color:var(--ink);font-variant-numeric:tabular-nums}

  /* ---- 섹션 ---- */
  .sec{margin:60px 0 0;scroll-margin-top:84px}
  .sec-h{margin:0;font-size:24px;font-weight:750;letter-spacing:-.03em;line-height:1.25}
  .sec-h.bare{margin-bottom:18px}
  .sec-s{margin:6px 0 18px;color:var(--ink-3);font-size:13px;line-height:1.55}
  .sub-h{margin:34px 0 2px;font-size:17px;font-weight:700;letter-spacing:-.02em}
  .row{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;
       flex-wrap:wrap;margin-bottom:14px}
  .btn{font:inherit;font-size:13px;font-weight:650;padding:9px 18px;border-radius:999px;
       color:var(--ink);cursor:pointer;transition:transform .15s,background .2s}
  .btn:hover{background:var(--glass-strong)}
  .btn:active{transform:scale(.97)}

  .pill{display:inline-flex;align-items:center;padding:6px 13px;border-radius:999px;
        font-size:12.5px;font-weight:700;margin:0 6px 6px 0;line-height:1.35}
  .pill.up{background:var(--up-soft);color:var(--up)}
  .pill.down{background:var(--down-soft);color:var(--down)}
  .pill.ok{background:var(--ok-soft);color:var(--ok)}
  .pill.flat{background:var(--chip-bg);color:var(--ink-2)}

  /* ---- 시세표 ---- */
  .tbl{overflow-x:auto;-webkit-overflow-scrolling:touch}
  table.px{width:100%;border-collapse:separate;border-spacing:0;font-variant-numeric:tabular-nums}
  table.px.wide{min-width:560px}
  table.px th{padding:13px 18px;font-size:12px;font-weight:650;color:var(--ink-3);
              text-align:left;white-space:nowrap;vertical-align:bottom}
  table.px td{padding:14px 18px;border-top:1px solid var(--line);vertical-align:middle}
  table.px .r{text-align:right}
  table.px th.r{text-align:right}
  table.px tr.grp td{background:var(--chip-bg);color:var(--ink-3);font-size:12px;
                     font-weight:700;padding:9px 18px}
  .nm{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-weight:650;font-size:14px}
  .sub{margin-top:2px;font-size:12px;color:var(--ink-3);font-weight:400}
  .num{font-size:15px;font-weight:700}
  .tag{font-size:10.5px;font-weight:650;padding:2px 8px;border-radius:999px;
       background:var(--accent-soft);color:var(--accent);white-space:nowrap}
  .tag.stale{background:var(--warn-soft);color:var(--warn)}
  .tag.fail{background:var(--up-soft);color:var(--up)}
  .chg{font-size:13.5px;font-weight:700;white-space:nowrap}
  .chg.up{color:var(--up)} .chg.down{color:var(--down)} .chg.flat{color:var(--ink-3)}
  .good{color:var(--ok)} .bad{color:var(--up)}
  .note{margin:10px 4px 0;font-size:11.5px;color:var(--ink-3);line-height:1.7;max-width:78ch}
  .note b{color:var(--ink-2)}
  .stack{margin-top:16px}
  .mx-title{padding:14px 18px 4px;font-size:14px;font-weight:700}
  .mx-title span{display:block;margin-top:2px;font-size:12px;color:var(--ink-3);font-weight:400}
  .kv td{padding:15px 18px}
  .kv .big{font-size:22px;font-weight:750;letter-spacing:-.03em;text-align:right;white-space:nowrap}

  /* ---- 접기 ---- */
  details summary{list-style:none;cursor:pointer}
  details summary::-webkit-details-marker{display:none}
  .more{display:inline-flex;align-items:center;gap:8px;padding:9px 18px;margin-top:2px;
        border-radius:999px;font-size:13px;font-weight:650;color:var(--accent);
        transition:background .2s}
  .more:hover{background:var(--accent-soft)}
  .more::after{content:"";width:7px;height:7px;border-right:2px solid currentColor;
        border-bottom:2px solid currentColor;transform:rotate(45deg) translateY(-2px);
        transition:transform .25s}
  details[open]>.more::after{transform:rotate(-135deg) translate(-2px,0)}
  details[open]>.more{color:var(--ink-3)}
  .fold{margin-top:12px}

  /* ---- 차트 ---- */
  .chart{padding:20px 22px 14px;margin-bottom:14px}
  .chart h3{margin:0;font-size:15px;font-weight:700;letter-spacing:-.02em}
  .chart .sec-s{margin:3px 0 12px;font-size:12px}
  .cv{position:relative;height:240px}


  /* ---- 그래프 가로 배치: 넓은 화면은 3열(본문보다 넓게), 좁은 화면은 1열 ---- */
  .charts{display:grid;grid-template-columns:1fr;gap:14px}
  .charts>*{min-width:0}
  .charts .chart{margin-bottom:0}
  @media (min-width:900px){
    .charts{grid-template-columns:repeat(3,minmax(0,1fr));
            width:min(1240px,calc(100vw - 48px));
            margin-left:calc(50% - min(620px,50vw - 24px))}
    .charts .chart{padding:18px 18px 12px}
    .charts .cv{height:260px}
  }

  /* ---- 기사 ---- */
  .grp-h{display:flex;align-items:center;gap:10px;margin:36px 0 14px;
         font-size:17px;font-weight:700;letter-spacing:-.02em}
  .grp-h:first-of-type{margin-top:4px}
  .grp-h em{font-style:normal;font-size:12px;font-weight:650;color:var(--ink-3);
            background:var(--chip-bg);padding:2px 10px;border-radius:999px}
  .card{display:block;padding:20px 22px;margin-bottom:12px;border-radius:var(--r-lg);
        transition:transform .2s,background .2s}
  .card:hover{transform:translateY(-2px);background:var(--glass-strong)}
  .card.compact{padding:17px 20px}
  .meta{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:9px;
        font-size:12px;color:var(--ink-3)}
  .region{padding:2px 10px;border-radius:999px;background:var(--accent-soft);
          color:var(--accent);font-weight:700}
  .ttl{font-size:16.5px;font-weight:700;line-height:1.45;letter-spacing:-.02em;color:var(--ink)}
  .card.compact .ttl{font-size:15.5px}
  .ttl:hover{color:var(--accent)}
  .sum{margin:9px 0 0;font-size:14.5px;line-height:1.72;color:var(--ink-2)}
  .also{margin:6px 0 0;font-size:12.5px;color:var(--ink-3)}
  .also a{color:var(--ink-3);text-decoration:underline}
  .region.rep{background:rgba(15,39,68,.06);color:var(--ink-3);margin-right:6px}
  .empty{color:var(--ink-3);font-size:14px}

  /* ---- 흐름 · 시사점 ---- */
  .trend{padding:22px 24px;margin-bottom:12px}
  .trend h3{margin:0 0 8px;font-size:16.5px;font-weight:700;line-height:1.45;letter-spacing:-.02em}
  .trend p{margin:0;font-size:14.5px;line-height:1.75;color:var(--ink-2)}
  .insights{padding:10px 26px;background:linear-gradient(180deg,var(--accent-soft),transparent 140%),var(--glass-strong)}
  .insights ul{margin:0;padding:0;list-style:none}
  .insights li{position:relative;padding:16px 0 16px 22px;font-size:15px;line-height:1.75;
               color:var(--ink)}
  .insights li+li{border-top:1px solid var(--line)}
  .insights li::before{content:"";position:absolute;left:2px;top:27px;width:7px;height:7px;
               border-radius:50%;background:var(--accent)}
  .foot{margin-top:64px;font-size:12px;color:var(--ink-3);line-height:1.75}

  @media (max-width:600px){
    .wrap{padding:0 16px 56px}
    .hero{padding:38px 16px 0}
    .top{padding-left:16px}
    .jump a{padding:8px 10px}
    .chip{padding:7px 12px;font-size:12.5px}
    .sec{margin-top:48px}
    .sec-h{font-size:21px}
    .card,.trend{padding:17px 18px}
    .chart{padding:16px 16px 10px}
    .cv{height:210px}
    table.px th,table.px td{padding-left:14px;padding-right:14px}
    .insights{padding:6px 18px}
  }
  @media (prefers-reduced-motion:reduce){
    html{scroll-behavior:auto}
    *{transition:none !important}
  }
"""

_HEAD_FONTS = ('<meta name="color-scheme" content="light dark">'
               '<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>'
               '<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/'
               'pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css">')


def _w_dir(pct):
    """등락 문자열 → (방향 클래스, 기호, 절대값 문구). 한국식: 상승 빨강 / 하락 파랑."""
    if not pct or pct == "N/A":
        return "flat", "", "—"
    p = str(pct).strip()
    if p.startswith("+"):
        return "up", "▲ ", p.lstrip("+")
    if p.startswith("-") or p.startswith("−"):
        return "down", "▼ ", p.lstrip("-−")
    return "flat", "", p


def _w_chg(pct) -> str:
    cls, sym, txt = _w_dir(pct)
    return f'<span class="chg {cls}">{sym}{esc(txt)}</span>'


def _w_tag(text: str, stale: bool = False) -> str:
    if not text:
        return ""
    return f'<span class="tag{" stale" if stale else ""}">{esc(text)}</span>'


_WEATHER_JS = """
const spots = __SPOTS__;
// 날씨 코드 -> [심각도, 문구]. 시간 구간 안에서 가장 심한 날씨를 대표로 쓴다.
const KIND = c => c === 0 ? [0, "맑음"]
  : c <= 2 ? [1, "구름 조금"]
  : c === 3 ? [2, "흐림"]
  : (c === 45 || c === 48) ? [3, "안개"]
  : ((c >= 71 && c <= 77) || c === 85 || c === 86) ? [6, "눈"]
  : c >= 95 ? [7, "뇌우"]
  : [5, "비"];
const pick = (codes, a, b) => {
  let best = [-1, "—"];
  for (let h = a; h < b; h++) {
    if (codes[h] == null) continue;
    const k = KIND(codes[h]);
    if (k[0] > best[0]) best = k;
  }
  return best[1];
};

Promise.all(spots.map(s =>
  fetch("https://api.open-meteo.com/v1/forecast?latitude=" + s.lat
      + "&longitude=" + s.lon
      + "&hourly=weather_code"
      + "&daily=temperature_2m_max,temperature_2m_min"
      + "&timezone=Asia%2FSeoul&forecast_days=1")
    .then(r => r.json())
    .then(d => {
      const w = d.hourly.weather_code, dy = d.daily;
      const am = pick(w, 6, 12), pm = pick(w, 12, 18);
      const sky = am === pm ? "종일 " + am : "오전 " + am + " · 오후 " + pm;
      return '<span class="chip glass"><b>' + s.name + '</b><span class="t">'
           + Math.round(dy.temperature_2m_min[0]) + "\\u00B0 / "
           + Math.round(dy.temperature_2m_max[0]) + "\\u00B0</span><i>"
           + sky + "</i></span>";
    })
    .catch(() => '<span class="chip glass"><b>' + s.name + '</b><i>—</i></span>')
)).then(h => { document.getElementById('wx').innerHTML = h.join(''); });
"""

_CHART_JS = """
(function() {
  const D = __CD__;
  const css = getComputedStyle(document.documentElement);
  const INK = css.getPropertyValue('--ink').trim() || '#0e1b2e';
  Chart.defaults.font.family = css.getPropertyValue('--font').trim();
  Chart.defaults.color = css.getPropertyValue('--ink-3').trim();
  const solid = D.labels.length > 20 ? 0 : 3;

  // short: 선 끝 라벨에 쓰는 짧은 이름 (툴팁은 label 전체)
  const ds = (label, short, data, color, dash) => ({
    label, short, data, borderColor: color, backgroundColor: color,
    borderDash: dash ? [5, 4] : [],
    tension: .3, borderWidth: 2.25, pointRadius: solid,
    pointHoverRadius: 5, spanGaps: false
  });

  const full = v => '$' + Math.round(v).toLocaleString('en-US');

  // 선 오른쪽 끝에 이름과 최신 수치를 적는다 (겹치면 위아래로 벌림). TRDB와 같은 방식.
  const endLabels = { id: 'endLabels', afterDatasetsDraw(ch) {
    const g = ch.ctx, A = ch.chartArea, L = [];
    ch.data.datasets.forEach((d, i) => {
      let k = d.data.length - 1;
      while (k >= 0 && d.data[k] == null) k--;
      if (k < 0) return;
      const p = ch.getDatasetMeta(i).data[k];
      L.push({ x: p.x, y0: p.y, y: p.y, c: d.borderColor,
               t: (d.short || d.label) + ' ' + full(d.data[k]) });
    });
    L.sort((a, b) => a.y - b.y);
    const H = 15, lo = A.top + 4, hi = A.bottom - 2;
    L.forEach((l, i) => { l.y = Math.max(l.y, i ? L[i-1].y + H : lo); });
    for (let i = L.length - 1; i >= 0; i--)
      L[i].y = Math.min(L[i].y, i === L.length - 1 ? hi : L[i+1].y - H);
    g.save();
    g.font = '700 12px ' + Chart.defaults.font.family; g.textBaseline = 'middle';
    L.forEach(l => {
      g.fillStyle = g.strokeStyle = l.c;
      g.beginPath(); g.arc(l.x, l.y0, 3.5, 0, 7); g.fill();
      g.beginPath(); g.moveTo(l.x + 4, l.y0); g.lineTo(A.right + 9, l.y); g.stroke();
      g.fillStyle = INK; g.fillText(l.t, A.right + 12, l.y);
    });
    g.restore();
  }};

  const opts = pad => ({
    responsive: true, maintainAspectRatio: false,
    layout: { padding: { right: pad, top: 6 } },
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: { display: false },          // 선 끝에 이름과 수치가 있다
      tooltip: { padding: 10, cornerRadius: 10,
        callbacks: { label: c => c.dataset.label + ': '
        + (c.parsed.y == null ? '—' : full(c.parsed.y)) } }
    },
    scales: {
      y: { grid: { color: 'rgba(128,140,160,.16)' }, border: { display: false },
           ticks: { maxTicksLimit: 5, font: { size: 11 },
           callback: v => '$' + (v/1000).toFixed(1).replace(/\\.0$/, '') + 'k' } },
      x: { grid: { display: false },
           ticks: { maxRotation: 0, autoSkipPadding: 20, font: { size: 11 } } }
    }
  });

  const draw = (id, sets, pad) => {
    const el = document.getElementById(id);
    if (!el) return;
    new Chart(el, { type:'line', data:{ labels: D.labels, datasets: sets },
                    options: opts(pad), plugins: [endLabels] });
  };

  draw('ch_ni', [
    ds('현물 (Cash)', '현물', D.ni,    '#2f6bff', false),
    ds('선물 (3M)',   '3M',   D.ni_3m, '#9dbcff', true)
  ], 112);
  draw('ch_co', [
    ds('황산코발트',  '황산Co', D.co,       '#c2610c', false),
    ds('Co 금속환산', 'Co환산', D.co_metal, '#f2b45b', true)
  ], 120);
  draw('ch_li', [
    ds('현물 BG', 'BG', D.li_bat, '#0f9d76', false),
    ds('현물 TG', 'TG', D.li_ind, '#7fdcc0', false)
  ], 100);
})();
"""

_CSV_JS = """
function dlCsv() {
  const H = ['날짜','LME니켈현물','LME니켈3M','황산코발트','Co금속환산',
             'TG탄산리튬','BG탄산리튬','GFEX선물','USD/CNY'];
  const K = ['date','ni','ni_3m','co','co_metal','li_ind','li_bat','lc_fut','usd_cny'];
  fetch('__DATA__').then(r => r.json()).then(rows => {
    const csv = '\\uFEFF' + [H.join(',')]
      .concat(rows.map(r => K.map(k => (r[k] == null ? '' : r[k])).join(','))).join('\\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], {type:'text/csv;charset=utf-8'}));
    a.download = 'brdb_prices.csv';
    a.click();
  }).catch(() => alert('시세 데이터를 불러오지 못했습니다.'));
}
"""


def build_price_web(price_data: dict, usd_cny: float, hist: list,
                    data_path: str = "data/prices.json") -> str:
    if not price_data:
        return ""

    today   = now_kst().strftime("%Y.%m.%d")
    spreads = compute_spreads(price_data)

    badges = ""
    for k, label in [("탄산리튬", "LC"), ("니켈", "Ni")]:
        if k in spreads:
            s   = spreads[k]
            cls = "up" if s["spread"] > 0 else "down"
            badges += (f'<span class="pill {cls}">{label} {esc(s["structure"])} '
                       f'{s["spread_pct"]:+.1f}%</span>')

    def row(label, sub, usd, cny, pct, tag=""):
        return f"""
        <tr>
          <td><div class="nm">{esc(label)}{tag}</div>
              <div class="sub">{esc(sub)}</div></td>
          <td class="r"><div class="num">{usd}</div>
              <div class="sub">{cny}</div></td>
          <td class="r">{_w_chg(pct)}</td>
        </tr>"""

    FAIL_TAG = '<span class="tag fail">수집실패</span>'

    rows = ""
    for r in price_data.get("spot", []):
        if r.get("status") != "OK":
            rows += row(r.get("name", ""), r.get("name_en", ""), "—", "", "N/A", FAIL_TAG)
            continue
        tag   = _w_tag(r.get("basis"), r.get("delayed"))
        extra = f" · {r['metal_label']} 환산 ${r['usd_metal']:,.0f}" if r.get("usd_metal") else ""
        rows += row(
            r["name"].replace("배터리용 ", "BG ").replace("공업용 ", "TG "),
            (r.get("name_en") or "") + extra,
            _fmt(r.get("usd_excl"), "$"), _fmt(r.get("cny_excl"), "CNY "),
            r.get("change_pct"), tag)

    rows += f'<tr class="grp"><td colspan="3">선물 · USD/CNY {usd_cny:.2f}</td></tr>'

    for r in price_data.get("futures", []):
        if r.get("status") != "OK":
            rows += row(r.get("name", ""), r.get("ticker", ""), "—", "", "N/A", FAIL_TAG)
            continue
        if r.get("exchange") == "LME":
            usd, cny = r.get("latest"), r.get("latest_vat_excl")
        else:
            cny = r.get("latest_vat_excl")
            usd = round(cny / usd_cny) if cny else None
        rows += row(r["name"].replace(" 선물", ""), r.get("ticker", ""),
                    _fmt(usd, "$"), _fmt(cny, "CNY "), r.get("change_pct"),
                    _w_tag(r.get("basis"), r.get("delayed")))

    # --- 차트 ---
    recent = hist[-30:] if hist else []
    n_days = len(recent)
    CD = {
        "labels":   [h["date"][5:]     for h in recent],
        "ni":       [h.get("ni")       for h in recent],
        "ni_3m":    [h.get("ni_3m")    for h in recent],
        "co":       [h.get("co")       for h in recent],
        "co_metal": [h.get("co_metal") for h in recent],
        "li_ind":   [h.get("li_ind")   for h in recent],
        "li_bat":   [h.get("li_bat")   for h in recent],
    }

    def canvas(cid, title, sub):
        return f"""
      <div class="chart panel">
        <h3>{title}</h3>
        <p class="sec-s">{sub}</p>
        <div class="cv"><canvas id="{cid}"></canvas></div>
      </div>"""

    note = ("데이터가 하루치입니다. 며칠 누적되면 추세가 보입니다."
            if n_days < 3 else f"최근 {n_days}일 · 현물 기준 (니켈만 3M 선물 병기)")

    chart_block = f"""
      <h3 class="sub-h">시세 추이</h3>
      <p class="sec-s">{note}</p>
      <div class="charts">
      {canvas("ch_ni", "니켈",   "LME Cash · 3M 선물")}
      {canvas("ch_co", "코발트", "SMM 황산코발트 · Co 금속환산")}
      {canvas("ch_li", "리튬",   "SMM 공업용(TG) · 배터리용(BG) 현물")}
      </div>
      <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
      <script>{_CHART_JS.replace("__CD__", json.dumps(CD, ensure_ascii=False))}</script>"""

    return f"""
  <section class="sec" id="price">
    <h2 class="sec-h">SMM · LME 배터리 소재 시세</h2>
    <p class="sec-s">{today} · SMM 증치세 제외 · 품목 옆 태그가 시세 기준 시점</p>
    <div class="row">
      <div>{badges}</div>
      <button class="btn glass" onclick="dlCsv()">CSV 받기</button>
    </div>
    <div class="tbl panel">
      <table class="px">
        <thead><tr>
          <th>품목</th><th class="r">USD/t · CNY/t</th><th class="r">등락</th>
        </tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </div>
    {chart_block}
  </section>
  <script>{_CSV_JS.replace("__DATA__", data_path)}</script>"""


def build_web(data, price_data=None, usd_cny=7.25, hist=None, in_archive=False):
    today        = now_kst().strftime("%Y년 %m월 %d일")
    archive_href = "index.html" if in_archive else "archive/index.html"
    data_path    = "../data/prices.json" if in_archive else "data/prices.json"
    price_web    = build_price_web(price_data, usd_cny, hist or [], data_path)

    by_tag = {}
    for a in data.get("articles", []):
        by_tag.setdefault(a.get("tag", "기타"), []).append(a)

    def card(a, compact=False):
        url    = esc(a.get("real_url") or a.get("link", ""))
        region = (f'<span class="region">{esc(a.get("region", ""))}</span>'
                  if a.get("region") else "")
        summ   = (f'<p class="sum">{esc(a.get("summary", ""))}</p>'
                  if a.get("summary") else "")
        also   = a.get("also") or []
        if also:
            links = ", ".join(f'<a href="{esc(x.get("link", ""))}" target="_blank" rel="noopener">'
                              f'{esc(x.get("source", "") or "링크")}</a>' for x in also[:6])
            summ += f'<p class="also">같은 소식: {links}</p>'
        if a.get("repeat"):
            region = '<span class="region rep">이전 보도 후속</span>' + region
        return f"""
        <article class="card glass{' compact' if compact else ''}">
          <div class="meta">{region}<span>{esc(a.get('source', ''))} · {esc(a.get('date', ''))}</span></div>
          <a class="ttl" href="{url}" target="_blank" rel="noopener">{esc(a.get('title', ''))}</a>
          {summ}
        </article>"""

    sections = ""
    for tag in TAG_ORDER:
        arts = by_tag.get(tag)
        if not arts:
            continue
        head, rest = arts[:3], arts[3:]
        rest_html = ""
        if rest:
            rest_html = f"""
            <details>
              <summary class="more">나머지 {len(rest)}건 보기</summary>
              <div class="fold">{''.join(card(a, True) for a in rest)}</div>
            </details>"""
        sections += f"""
        <h3 class="grp-h">{esc(tag)}<em>{len(arts)}</em></h3>
        {''.join(card(a) for a in head)}{rest_html}"""

    trends = ""
    for t in data.get("trends", []):
        trends += f"""
        <div class="trend panel">
          <h3>{esc(t.get('title', ''))}</h3>
          <p>{esc(t.get('body', ''))}</p>
        </div>"""

    insights = "".join(f"<li>{esc(ins)}</li>" for ins in data.get("insights", []))

    weather_js = _WEATHER_JS.replace("__SPOTS__",
                                     json.dumps(WEATHER_SPOTS, ensure_ascii=False))
    jump = ('<a href="#price">시세</a>' if price_web else "") + \
           '<a href="#news">기사</a><a href="#trends">흐름</a><a href="#insights">시사점</a>'

    return f"""<!DOCTYPE html>
<html lang="ko"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
{_HEAD_FONTS}
<title>Battery Recycling Daily Brief — {today}</title>
<style>{_WEB_CSS}</style></head><body>

<header class="top glass">
  <a class="brand" href="#top">BRDB</a>
  <nav class="jump" aria-label="섹션 이동">{jump}</nav>
  <a class="arch" href="{archive_href}">아카이브</a>
</header>

<div class="hero" id="top">
  <h1>Battery Recycling<br>Daily Brief</h1>
  <p class="date">{today}</p>
  <div id="wx" class="wx"><span class="chip glass">날씨 불러오는 중…</span></div>
</div>

<main class="wrap">
  {price_web}

  <section class="sec" id="news">
    <h2 class="sec-h">분야별 기사</h2>
    <p class="sec-s">분야별 상위 3건 표시 · 4번째부터는 펼쳐서 확인</p>
    {sections or '<p class="empty">기사 없음</p>'}
  </section>

  <section class="sec" id="trends">
    <h2 class="sec-h bare">오늘의 산업 흐름</h2>
    {trends}
  </section>

  <section class="sec" id="insights">
    <h2 class="sec-h bare">재활용 사업자 관점 시사점</h2>
    <div class="insights panel"><ul>{insights}</ul></div>
  </section>

  <footer class="foot">
    Battery Recycling Daily Brief · {today}<br>
    &copy; Ben Seo · Sales &amp; Marketing Division / SungEel HiTech
  </footer>
</main>

<script>{weather_js}</script>
</body></html>"""

_ARCHIVE_JS = """
const DATES = __DATES__;
const SET   = new Set(DATES);

let cur;
const pad = n => String(n).padStart(2, '0');
const ym  = d => d.getFullYear() + '-' + pad(d.getMonth() + 1);

function render() {
  const y = cur.getFullYear(), m = cur.getMonth();
  const first = new Date(y, m, 1).getDay();
  const days  = new Date(y, m + 1, 0).getDate();

  let cells = '';
  for (let i = 0; i < first; i++) cells += '<span></span>';
  for (let d = 1; d <= days; d++) {
    const key = y + '-' + pad(m + 1) + '-' + pad(d);
    cells += SET.has(key)
      ? '<a class="on" href="' + key + '.html">' + d + '</a>'
      : '<span class="off">' + d + '</span>';
  }
  document.getElementById('cal').innerHTML = cells;
  document.getElementById('label').textContent = y + '년 ' + (m + 1) + '월';

  const minM = DATES[DATES.length - 1].slice(0, 7);
  const maxM = DATES[0].slice(0, 7);
  document.getElementById('prev').disabled = ym(cur) <= minM;
  document.getElementById('next').disabled = ym(cur) >= maxM;
}

function move(n) {
  cur = new Date(cur.getFullYear(), cur.getMonth() + n, 1);
  render();
}

(function () {
  const latest = DATES[0] || new Date().toISOString().slice(0, 10);
  cur = new Date(+latest.slice(0, 4), +latest.slice(5, 7) - 1, 1);
  render();
})();
"""

_ARCHIVE_CSS = _WEB_CSS + """
  .top.slim,.hero.slim{max-width:560px}
  .hero.slim{padding-top:40px}
  .hero.slim h1{font-size:clamp(30px,6vw,44px)}
  .cal-card{padding:22px;border-radius:var(--r-lg);margin-top:26px}
  .cal-nav{display:flex;align-items:center;justify-content:space-between;margin-bottom:18px}
  .cal-nav b{font-size:17px;font-weight:700;letter-spacing:-.02em}
  .cal-nav button{width:38px;height:38px;border-radius:50%;border:1px solid var(--edge);
        background:var(--glass-strong);color:var(--ink);font-size:19px;line-height:1;
        cursor:pointer;transition:transform .15s}
  .cal-nav button:active{transform:scale(.94)}
  .cal-nav button:disabled{opacity:.3;cursor:default}
  .wd,#cal{display:grid;grid-template-columns:repeat(7,1fr);gap:6px}
  .wd span{text-align:center;font-size:12px;color:var(--ink-3);font-weight:650;padding-bottom:6px}
  #cal a,#cal span{display:flex;align-items:center;justify-content:center;height:42px;
        border-radius:12px;font-size:14px;font-variant-numeric:tabular-nums}
  #cal a.on{background:var(--accent);color:var(--accent-ink);font-weight:700;
        transition:transform .15s,filter .2s}
  #cal a.on:hover{transform:translateY(-1px);filter:brightness(1.1)}
  #cal span.off{color:var(--ink-3);opacity:.4}
  .all{margin-top:22px}
  .dates{margin-top:12px}
  .dates a{display:inline-block;padding:7px 13px;margin:0 6px 7px 0;border-radius:999px;
        font-size:12.5px;font-weight:600;color:var(--ink-2);font-variant-numeric:tabular-nums}
  .dates a:hover{color:var(--accent)}
  .back{display:inline-block;margin-top:22px;font-size:13px;font-weight:650;color:var(--accent)}
"""


def build_archive_index():
    files = sorted(glob.glob("docs/archive/*.html"), reverse=True)
    dates = [os.path.basename(f)[:-5] for f in files
             if os.path.basename(f) != "index.html"]
    dates = sorted([d for d in dates if re.match(r"\d{4}-\d{2}-\d{2}$", d)],
                   reverse=True)

    if dates:
        links = "".join(f'<a class="glass" href="{d}.html">{d}</a>' for d in dates)
        cal_block = f"""
  <div class="cal-card glass">
    <div class="cal-nav">
      <button id="prev" onclick="move(-1)" aria-label="이전 달">&lsaquo;</button>
      <b id="label"></b>
      <button id="next" onclick="move(1)" aria-label="다음 달">&rsaquo;</button>
    </div>
    <div class="wd"><span>일</span><span>월</span><span>화</span><span>수</span>
      <span>목</span><span>금</span><span>토</span></div>
    <div id="cal"></div>
  </div>
  <details class="all">
    <summary class="more">전체 목록 {len(dates)}건</summary>
    <div class="dates">{links}</div>
  </details>
  <script>{_ARCHIVE_JS.replace("__DATES__", json.dumps(dates))}</script>"""
    else:
        cal_block = '<p class="empty">아직 없습니다.</p>'

    html = f"""<!DOCTYPE html><html lang="ko"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
{_HEAD_FONTS}
<title>Daily Brief 아카이브</title>
<style>{_ARCHIVE_CSS}</style></head><body>
<header class="top slim glass">
  <a class="brand" href="../index.html">BRDB</a>
  <nav class="jump"></nav>
  <a class="arch" href="../index.html">오늘 브리핑</a>
</header>
<div class="hero slim">
  <h1>Daily Brief<br>아카이브</h1>
  <p class="date">총 {len(dates)}건</p>
</div>
<main class="wrap narrow">
  {cal_block}
</main></body></html>"""

    with open("docs/archive/index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"  아카이브 인덱스: {len(dates)}건")


# ============================================================
# 이메일 (시세 + 시사점 + 웹 링크)
# ============================================================
def _source_badge(source: str) -> str:
    colors = {"LME": ("#dbeafe", "#1d4ed8"), "SMM": ("#f0fdf4", "#15803d")}
    bg, fg = colors.get(source, ("#f1f5f9", "#64748b"))
    return (f'<span style="display:inline-block;background:{bg};color:{fg};'
            f'font-size:9px;font-weight:700;padding:1px 5px;border-radius:3px;'
            f'margin-left:4px;vertical-align:middle;">{source}</span>')


def build_price_section(price_data: dict, usd_cny: float) -> str:
    today   = now_kst().strftime("%Y.%m.%d")
    spreads = compute_spreads(price_data)

    spread_badges = ""
    for k, label in [("탄산리튬", "LC"), ("니켈", "Ni")]:
        if k in spreads:
            s   = spreads[k]
            clr = "#c0392b" if s["spread"] > 0 else "#2563eb"
            sep = "&nbsp;&nbsp;" if spread_badges else ""
            spread_badges += (
                f'{sep}<span style="display:inline-block;background:{clr};color:#fff;'
                f'font-size:11px;font-weight:700;padding:3px 8px;border-radius:4px;">'
                f'{label} {s["structure"]} {s["spread_pct"]:+.1f}%</span>')

    FAIL_BADGE = ('<span style="display:inline-block;background:#fee2e2;color:#b91c1c;'
                  'font-size:9px;font-weight:700;padding:1px 5px;border-radius:3px;'
                  'margin-left:3px;vertical-align:middle;">수집실패</span>')

    def trow(label, sub, badges, price_cell, extra_cell, pct):
        return f"""
        <tr>
          <td style="padding:12px 14px;border-bottom:1px solid #e8edf2;font-family:'Malgun Gothic',Arial,sans-serif;">
            <b style="font-size:13px;color:#0f2744;">{esc(label)}</b>{badges}<br>
            <span style="font-size:11px;color:#8f9ba8;">{esc(sub)}</span></td>
          <td style="padding:12px 14px;border-bottom:1px solid #e8edf2;text-align:right;font-family:'Malgun Gothic',Arial,sans-serif;">{price_cell}</td>
          <td style="padding:12px 14px;border-bottom:1px solid #e8edf2;text-align:right;font-family:'Malgun Gothic',Arial,sans-serif;">{extra_cell}</td>
          <td style="padding:12px 14px;border-bottom:1px solid #e8edf2;text-align:center;font-weight:700;font-size:13px;color:{_pct_color(pct)};font-family:'Malgun Gothic',Arial,sans-serif;">{pct or '—'}</td>
        </tr>"""

    spot_rows = ""
    for r in price_data["spot"]:
        ok   = r.get("status") == "OK"
        name = r.get("name", "")
        src  = r.get("source", "SMM")
        pct  = r.get("change_pct", "N/A") if ok else "N/A"

        badges = _source_badge(src)
        badges += (_basis_badge(r.get("basis"), r.get("delayed")) if ok else FAIL_BADGE)

        if ok:
            price_cell = (f'<b style="font-size:13px;">{_fmt(r.get("usd_excl"), "$")}</b>'
                          f'<br><span style="color:#aaaaaa;font-size:11px;">'
                          f'{_fmt(r.get("cny_excl"), "CNY")}</span>')
        else:
            price_cell = '<span style="color:#aaaaaa;">—</span>'

        if ok and r.get("usd_metal"):
            extra_cell = (f'<b style="font-size:12px;">{_fmt(r.get("usd_metal"), "$")}</b>'
                          f'<br><span style="color:#aaaaaa;font-size:10px;">'
                          f'{r.get("metal_label")} 금속환산</span>')
        elif ok and src == "LME":
            extra_cell = '<span style="color:#94a3b8;font-size:11px;">직접 금속가</span>'
        else:
            extra_cell = '<span style="color:#d1d5db;">—</span>'

        spot_rows += trow(
            name.replace("배터리용 ", "BG ").replace("공업용 ", "TG "),
            r.get("name_en", ""), badges, price_cell, extra_cell, pct)

    fut_rows = ""
    for r in price_data["futures"]:
        ok  = r.get("status") == "OK"
        pct = r.get("change_pct", "N/A") if ok else "N/A"
        badges = (_basis_badge(r.get("basis"), r.get("delayed")) if ok else FAIL_BADGE)

        if ok:
            if r.get("exchange") == "LME":
                usd, cny = r.get("latest"), r.get("latest_vat_excl")
            else:
                cny = r.get("latest_vat_excl")
                usd = round(cny / usd_cny) if cny else None
            price_f = (f'<b style="font-size:13px;">{_fmt(usd, "$")}</b>'
                       f'<br><span style="color:#aaaaaa;font-size:11px;">'
                       f'{_fmt(cny, "CNY")}</span>')
            if r.get("exchange") == "LME":
                ref = '<span style="font-size:11px;color:#94a3b8;">LME Official</span>'
            else:
                ref = (f'<span style="font-size:10px;color:#aaaaaa;">고시가(VAT포함)</span><br>'
                       f'<b style="font-size:12px;color:#555;">{_fmt(r.get("latest"), "CNY")}</b>')
        else:
            price_f = '<span style="color:#aaaaaa;">—</span>'
            ref     = '<span style="color:#d1d5db;">—</span>'

        fut_rows += trow(r.get("name", "").replace(" 선물", ""),
                         r.get("ticker", ""), badges, price_f, ref, pct)

    return f"""
{_email_sec("배터리 소재 시세", "SMM · LME")}
  <tr>
    <td bgcolor="#ffffff" style="background:#ffffff;padding:0 22px 6px;">
      <p style="margin:0 0 4px;font-size:12px;color:#64748b;padding:0 8px;
                font-family:'Malgun Gothic',Arial,sans-serif;">
        {today} · SMM 증치세제외 기준 · 품목 옆 태그가 시세 기준 시점</p>
      <p style="margin:0 0 14px;padding:0 8px;">{spread_badges or '&nbsp;'}</p>

      <table width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff"
             style="font-size:13px;background:#ffffff;border:1px solid #e2e8f0;border-collapse:collapse;">
        <thead><tr bgcolor="#f8fafc" style="background:#f8fafc;">
          <td style="padding:10px 14px;font-size:11px;color:#475569;font-weight:700;border-bottom:2px solid #e2e8f0;font-family:'Malgun Gothic',Arial,sans-serif;">현물 · 품목</td>
          <td style="padding:10px 14px;text-align:right;font-size:11px;color:#475569;font-weight:700;border-bottom:2px solid #e2e8f0;font-family:'Malgun Gothic',Arial,sans-serif;">USD/t<br><span style="font-weight:400;font-size:10px;color:#94a3b8;">CNY/t</span></td>
          <td style="padding:10px 14px;text-align:right;font-size:11px;color:#475569;font-weight:700;border-bottom:2px solid #e2e8f0;font-family:'Malgun Gothic',Arial,sans-serif;">추가정보</td>
          <td style="padding:10px 14px;text-align:center;font-size:11px;color:#475569;font-weight:700;border-bottom:2px solid #e2e8f0;font-family:'Malgun Gothic',Arial,sans-serif;">등락</td>
        </tr></thead>
        <tbody>
          {spot_rows}
          <tr><td colspan="4" bgcolor="#f1f5f9" style="padding:8px 14px;background:#f1f5f9;
              font-size:11px;font-weight:700;color:#64748b;text-align:center;
              font-family:'Malgun Gothic',Arial,sans-serif;">
            선물 &nbsp;|&nbsp; USD/CNY {usd_cny:.2f} &nbsp;|&nbsp; GFEX 증치세제외</td></tr>
          {fut_rows}
        </tbody>
      </table>

      <p style="margin:10px 8px 0;color:#94a3b8;font-size:11px;text-align:right;
                font-family:'Malgun Gothic',Arial,sans-serif;">
        Co·Li 현물 <b>SMM</b> · Ni <b>LME</b> via Westmetall · LC 선물 <b>GFEX</b> via eastmoney</p>
    </td>
  </tr>"""


_EF   = "font-family:'Pretendard','Malgun Gothic','Apple SD Gothic Neo',Arial,sans-serif;"
_E_INK, _E_INK2, _E_INK3, _E_ACC, _E_LINE = "#0e1b2e", "#3d4c61", "#6b7a8f", "#1f5fe0", "#e3e9f1"
_TAG_CHIP = {   # 글자색, 배경색
    "원재료 및 시황":     ("#92400e", "#fef3c7"),
    "정책 및 규제":       ("#5b21b6", "#ede9fe"),
    "공급망 및 파트너십": ("#115e59", "#ccfbf1"),
    "투자 및 M&A":        ("#1e40af", "#dbeafe"),
    "기술 및 공정":       ("#9d174d", "#fce7f3"),
}
EMAIL_TOP_N = 6


def _email_sec(title: str, sub: str = "") -> str:
    """메일 섹션 제목 (왼쪽 파란 막대 + 제목). 표 기반이라 Outlook에서도 같게 보인다."""
    sub_html = (f'<span style="font-size:12px;font-weight:400;color:{_E_INK3};">'
                f'&nbsp;&nbsp;{esc(sub)}</span>' if sub else "")
    return f"""
  <tr><td style="padding:30px 30px 12px;">
    <table cellpadding="0" cellspacing="0" border="0"><tr>
      <td width="4" bgcolor="{_E_ACC}" style="background-color:{_E_ACC};width:4px;font-size:1px;">&nbsp;</td>
      <td style="padding-left:10px;font-size:16px;font-weight:700;color:{_E_INK};{_EF}">{esc(title)}{sub_html}</td>
    </tr></table>
  </td></tr>"""


def _email_top_articles(arts: list) -> list:
    """메일에 싣는 주요 기사: 점수 4 이상(이전 보도 후속 제외)에서 최대 6건.
    4점 이상이 3건 미만이면 3점으로 채운다."""
    pool = [a for a in arts if not a.get("repeat")]
    pool.sort(key=lambda a: (-int(a.get("score") or 0), -len(a.get("also") or [])))
    top = [a for a in pool if int(a.get("score") or 0) >= 4][:EMAIL_TOP_N]
    if len(top) < 3:
        top += [a for a in pool if a not in top and int(a.get("score") or 0) >= 3][:3 - len(top)]
    return top


def build_email(data, price_data=None, usd_cny=7.25, web_url=""):
    today = now_kst().strftime("%Y년 %m월 %d일")
    wd    = "월화수목금토일"[now_kst().weekday()]
    arts  = data.get("articles", [])

    # 받은편지함 미리보기 문구 (본문에는 안 보임)
    preheader = " · ".join(t.get("title", "") for t in data.get("trends", [])[:3])[:140]

    # 1) 오늘의 산업 흐름
    tr_html = ""
    for i, t in enumerate(data.get("trends", [])):
        sep = f"border-top:1px solid {_E_LINE};" if i else ""
        tr_html += f"""
    <tr><td style="{sep}padding:14px 0;">
      <p style="margin:0 0 6px;font-size:15px;font-weight:700;line-height:1.5;color:{_E_INK};{_EF}">{esc(t.get('title', ''))}</p>
      <p style="margin:0;font-size:14px;line-height:1.7;color:{_E_INK2};{_EF}">{esc(t.get('body', ''))}</p>
    </td></tr>"""
    tr_sec = ""
    if tr_html:
        tr_sec = _email_sec("오늘의 산업 흐름") + f"""
  <tr><td style="padding:0 30px;">
    <table width="100%" cellpadding="0" cellspacing="0" border="0">{tr_html}</table>
  </td></tr>"""

    # 2) 시사점
    ins_html = ""
    for i, ins in enumerate(data.get("insights", [])):
        ins_html += f"""
      <tr>
        <td valign="top" width="26" style="padding:9px 0;font-size:13px;font-weight:700;color:{_E_ACC};{_EF}">{i+1:02d}</td>
        <td style="padding:9px 0;font-size:14px;line-height:1.65;color:{_E_INK};{_EF}">{esc(ins)}</td>
      </tr>"""
    ins_sec = ""
    if ins_html:
        ins_sec = _email_sec("재활용 사업자 관점 시사점") + f"""
  <tr><td style="padding:0 30px;">
    <table width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f4f7fb"
           style="background-color:#f4f7fb;border-radius:8px;">
      <tr><td style="padding:8px 18px;">
        <table width="100%" cellpadding="0" cellspacing="0" border="0">{ins_html}</table>
      </td></tr>
    </table>
  </td></tr>"""

    # 3) 시세
    price_sec = build_price_section(price_data, usd_cny) if price_data else ""

    # 4) 전체 보기 (주제별 건수)
    by_tag = {}
    for a in arts:
        by_tag[a.get("tag", "")] = by_tag.get(a.get("tag", ""), 0) + 1
    tag_line = " &nbsp;·&nbsp; ".join(f'{esc(t)} <b style="color:#ffffff;">{by_tag[t]}</b>'
                                      for t in TAG_ORDER if by_tag.get(t))
    n_trend  = len(data.get("trends", []))
    cta = f"""
  <tr><td style="padding:34px 30px 8px;">
    <table width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{_E_INK}"
           style="background-color:{_E_INK};border-radius:12px;">
      <tr><td style="padding:30px 26px 28px;text-align:center;">
        <p style="margin:0 0 6px;font-size:12px;font-weight:700;letter-spacing:2px;color:#8fb3ff;{_EF}">
          TODAY'S FULL BRIEF</p>
        <p style="margin:0 0 6px;font-size:19px;font-weight:700;line-height:1.45;color:#ffffff;{_EF}">
          오늘 선별된 기사 {len(arts)}건은 웹에서 확인하세요</p>
        <p style="margin:0 0 22px;font-size:12px;line-height:1.7;color:#a9b6c8;{_EF}">{tag_line}</p>
        <table width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
          <td align="center" bgcolor="#ffd43b" style="background-color:#ffd43b;border-radius:10px;">
            <a href="{web_url}" target="_blank"
               style="display:block;padding:20px 12px;font-size:19px;font-weight:800;
                      color:{_E_INK};text-decoration:none;{_EF}">전체 브리프 열기 &rarr;</a>
          </td></tr></table>
        <p style="margin:16px 0 0;font-size:12px;color:#a9b6c8;{_EF}">
          주제별 기사 · 원문 링크 · 30일 시세 추이 · CSV 내려받기</p>
      </td></tr>
    </table>
  </td></tr>"""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<meta name="color-scheme" content="light only">
<!--[if mso]>
<xml><o:OfficeDocumentSettings><o:AllowPNG/>
<o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml>
<![endif]-->
<style type="text/css">
  body {{ margin:0; padding:0; background-color:#e9eff6;
          -webkit-text-size-adjust:100%; -ms-text-size-adjust:100%; }}
  table {{ border-collapse:collapse; mso-table-lspace:0pt; mso-table-rspace:0pt; }}
  a {{ text-decoration:none; }}
  @media only screen and (max-width:620px) {{
    .wrap {{ padding:0 !important; }}
  }}
</style>
</head>
<body style="margin:0;padding:0;background-color:#e9eff6;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{esc(preheader)}</div>
<table width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#e9eff6" style="background-color:#e9eff6;">
<tr><td class="wrap" align="center" style="padding:24px 12px;">
<!--[if mso]><table align="center" width="680" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table align="center" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff"
       style="max-width:680px;margin:0 auto;background-color:#ffffff;border-radius:12px;">

  <tr>
    <td bgcolor="{_E_INK}" style="background-color:{_E_INK};padding:30px 30px 26px;border-radius:12px 12px 0 0;">
      <p style="margin:0 0 8px;font-size:11px;font-weight:700;letter-spacing:2px;color:#8fb3ff;{_EF}">
        BATTERY RECYCLING DAILY BRIEF</p>
      <p style="margin:0;font-size:24px;font-weight:700;color:#ffffff;{_EF}">{today} ({wd})</p>
      <p style="margin:10px 0 0;font-size:13px;color:#a9b6c8;{_EF}">
        선별 기사 {len(arts)}건 · 산업 흐름 {len(data.get('trends', []))}건 · 시사점 {len(data.get('insights', []))}개</p>
    </td>
  </tr>

  {price_sec}
  {tr_sec}
  {ins_sec}
  {cta}

  <tr>
    <td style="padding:26px 30px 28px;text-align:center;border-top:1px solid {_E_LINE};">
      <p style="margin:0 0 4px;font-size:12px;color:{_E_INK3};{_EF}">
        Battery Recycling Daily Brief &nbsp;|&nbsp; {today}</p>
      <p style="margin:0;font-size:11px;color:#94a3b8;{_EF}">
        &copy; Ben Seo, Sales &amp; Marketing Division / SungEel HiTech</p>
    </td>
  </tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table>
</body></html>"""


# ============================================================
# Gmail 발송
# ============================================================
def send_email(html_body):
    today = now_kst().strftime("%Y년 %m월 %d일")
    if TEST_MODE:
        to_addr, bcc = GMAIL_USER, []          # 테스트: 본인 계정만, BCC 없음
        subject = f"[TEST] [배터리 산업 Daily Brief] {today} {now_kst():%H:%M}"
    else:
        to_addr = TO_EMAIL
        bcc = [a.strip() for a in BCC_EMAIL.split(',') if a.strip()] if BCC_EMAIL else []
        subject = f"[배터리 산업 Daily Brief] {today}"
    msg   = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = GMAIL_USER
    msg["To"]      = to_addr
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(GMAIL_USER, GMAIL_APP_PASS)
        smtp.sendmail(GMAIL_USER, [to_addr] + bcc, msg.as_string())

    print(f"발송 완료 -> {'TEST(발신 계정 본인)' if TEST_MODE else TO_EMAIL} (BCC {len(bcc)}명)")


# ============================================================
# 메인
# ============================================================
def _as_text(v) -> str:
    """Gemini가 문자열 자리에 dict·list·숫자를 넣어도 문자열로 바꾼다."""
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        for k in ("text", "body", "content", "insight", "summary", "title"):
            if isinstance(v.get(k), str) and v[k].strip():
                head = v.get("title") if k != "title" and isinstance(v.get("title"), str) else ""
                return (f"{head.strip()}: {v[k].strip()}" if head and head.strip() else v[k].strip())
        return " ".join(_as_text(x) for x in v.values() if x).strip()
    if isinstance(v, (list, tuple)):
        return " ".join(_as_text(x) for x in v if x).strip()
    return str(v)


def _normalize_brief(data) -> dict:
    """Gemini JSON 응답을 렌더러가 기대하는 형태로 맞춘다.

    JSON 모드는 스키마를 강제하지 않는다. 2026-12-03 실행에서 trends가
    [{"title","body"}] 대신 ["문장", ...]으로 와서 build_web이 중단됐다.
      articles : dict 목록. dict가 아닌 항목은 버린다.
      trends   : {"title","body"} 목록. 문자열이면 body로 넣는다.
      insights : 문자열 목록.
    """
    if isinstance(data, list):        # 최상위가 배열로 온 경우
        data = data[0] if data and isinstance(data[0], dict) else {}
    if not isinstance(data, dict):
        data = {}

    arts = []
    for a in data.get("articles") or []:
        if not isinstance(a, dict):
            continue
        for k in ("title", "source", "date", "link", "summary", "tag", "region"):
            if k in a and not isinstance(a[k], str):
                a[k] = _as_text(a[k])
        arts.append(a)

    trends = []
    for t in data.get("trends") or []:
        if isinstance(t, dict):
            title, body = _as_text(t.get("title")), _as_text(t.get("body"))
            if not body:
                body = _as_text({k: v for k, v in t.items() if k != "title"})
        else:
            title, body = "", _as_text(t)
        if title or body:
            trends.append({"title": title, "body": body})

    insights = [s for s in (_as_text(x) for x in (data.get("insights") or [])) if s]

    fixed = {"articles": arts, "trends": trends, "insights": insights}
    for k, v in data.items():          # 그 밖의 키는 그대로 둔다
        fixed.setdefault(k, v)
    return fixed


def _skip_backup_schedule() -> bool:
    """GitHub 예약 실행(cron)은 백업이다.

    정시 실행은 외부 크론(cron-job.org)이 '수동 실행' 신호로 건다.
    GitHub 예약 실행은 몇 시간씩 늦게 도착하므로, 직전 성공 후
    BACKUP_GAP 이내면 건너뛴다. 외부 크론이 멈췄을 때만 대신 돈다.
    """
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        return False
    try:
        with open(LAST_RUN_JSON, encoding="utf-8") as f:
            last = datetime.fromisoformat(json.load(f)["started_utc"])
    except Exception:
        return False
    gap = RUN_STARTED_UTC - last
    if gap < BACKUP_GAP:
        print(f"예약 실행(백업): 직전 성공 후 {gap.total_seconds()/3600:.1f}시간 - 건너뜀")
        return True
    return False


BACKUP_GAP = timedelta(hours=25)   # 외부 크론(매일 06시)이 성공했으면 다음 날 06시까지 최대 24시간이라 그보다 길 때만 백업 실행


async def main():
    print("=== BRDB 시작 ===" + ("  [TEST 모드: 발신 계정 본인에게만 발송, BCC 없음]" if TEST_MODE else ""))
    if _skip_backup_schedule():
        return

    usd_cny    = get_usd_cny_rate()
    price_data = None
    try:
        price_data = await scrape_smm_prices(usd_cny)
    except Exception as e:
        print(f"W SMM 수집 실패({e}) - 시세없이 계속")
    recalc_spot_change(price_data)

    print("\n[SMM 목록 페이지 수집 (RSS 대체용)]")
    smm_web  = await fetch_smm_web(get_cutoff_utc())
    articles = collect_rss(smm_web)
    if not articles:
        print("기사없음 - 종료")
        return

    articles = await enrich_articles(articles)
    sent     = load_sent()
    if REPLAY_MODE:
        try:
            with open(REPLAY_JSON, encoding="utf-8") as f:
                sent = {"links": {}, "titles": {}, "recent": json.load(f).get("recent", [])}
            print(f"  [재현 모드] 발송 기록 제외 끔, 직전 브리프 {len(sent['recent'])}건 기준")
        except Exception as ex:
            print(f"  W 재현 설정 읽기 실패({ex})")
    data     = _normalize_brief(analyze(articles, price_data=price_data, usd_cny=usd_cny, sent=sent))

    from collections import Counter
    arts = data.get("articles", [])
    print(f"\n[선별 결과] {len(arts)}건")
    for t, n in Counter(a.get("tag", "?") for a in arts).most_common():
        print(f"  {t}: {n}건")
    for a in arts:
        print(f"  [{a.get('tag','?')[:8]:<8}] {a.get('title','')[:50]}")
    print(f"[트렌드] {len(data.get('trends', []))}개  "
          f"[시사점] {len(data.get('insights', []))}개")

    hist = append_price_history(price_data, usd_cny)

    os.makedirs("docs/archive", exist_ok=True)
    open("docs/.nojekyll", "w").close()   # Jekyll 처리 건너뛰기

    stamp = now_kst().strftime("%Y-%m-%d")
    if TEST_MODE:
        os.makedirs("docs/test", exist_ok=True)
        for a in data.get("articles", []):
            _audit("final", "selected", a)
        with open("docs/test/audit.json", "w", encoding="utf-8") as f:
            json.dump({"run_kst": now_kst().strftime("%Y-%m-%d %H:%M"),
                       "cutoff_kst": (get_cutoff_utc() + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M"),
                       "model": GEMINI_MODEL_USED, "records": AUDIT},
                      f, ensure_ascii=False, indent=0)
        print(f"감사 기록(TEST): docs/test/audit.json ({len(AUDIT)}건)")
        with open("docs/test/index.html", "w", encoding="utf-8") as f:
            f.write(build_web(data, price_data, usd_cny, hist, in_archive=True))
        print("웹 저장(TEST): docs/test/index.html")
        web_url = f"{WEB_BASE}/test/index.html"
    else:
        with open("docs/index.html", "w", encoding="utf-8") as f:
            f.write(build_web(data, price_data, usd_cny, hist, in_archive=False))
        with open(f"docs/archive/{stamp}.html", "w", encoding="utf-8") as f:
            f.write(build_web(data, price_data, usd_cny, hist, in_archive=True))
        build_archive_index()
        print(f"웹 저장 완료: docs/index.html, docs/archive/{stamp}.html")
        web_url = f"{WEB_BASE}/archive/{stamp}.html"

    send_email(build_email(data, price_data=price_data,
                           usd_cny=usd_cny, web_url=web_url))
    if not TEST_MODE:
        save_last_run()     # 발송까지 성공했을 때만 기록 → 실패 구간은 다음 실행이 덮음
        save_sent(sent, data.get("articles", []))
    print("=== 완료 ===")


if __name__ == "__main__":
    asyncio.run(main())
