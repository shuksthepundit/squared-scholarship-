#!/usr/bin/env python3
"""
Global Scholarship Tracker
==========================
Lists scholarship programmes by CONTINENT -> COUNTRY with requirements, benefits, target
sectors, and the sponsor's mission / purpose / vision. Refreshes daily.

What an update does
  1. Loads the built-in programme list (+ anything in custom_scholarships.json)
  2. Visits every programme's official page, detects changes, and tries to
     pull a deadline hint from the page text
  3. Pulls fresh scholarship headlines per continent (Google News RSS)
  4. Writes scholarships.html, scholarships.json, scholarships.csv

Usage
  python scholarship_tracker.py                 # one update now
  python scholarship_tracker.py --daemon        # stay running, update daily at 06:00
  python scholarship_tracker.py --daemon --at 05:30
  python scholarship_tracker.py --no-fetch      # rebuild output from stored data only

Or schedule a single run per day instead of --daemon:
  Linux/macOS cron :  0 6 * * *  /usr/bin/python3 /path/scholarship_tracker.py
  Windows          :  Task Scheduler -> daily -> python scholarship_tracker.py

Only the Python standard library is needed.

NOTE: Sponsor mission/purpose/vision texts are short paraphrases. Deadlines and
requirements change every cycle, so always confirm on the official page (linked
on every card) before applying.
"""
import argparse, csv, hashlib, html, json, re, sqlite3, time
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "scholarships.db"
OUT_HTML, OUT_JSON, OUT_CSV = (BASE / "scholarships.html", BASE / "scholarships.json", BASE / "scholarships.csv")
CUSTOM = BASE / "custom_scholarships.json"
UA = "Mozilla/5.0 (compatible; ScholarshipTracker/1.0)"
CONTINENTS = ["Africa", "Asia", "Europe", "North America", "South America",
              "Oceania", "Antarctica", "Global / Multi-region"]

# --------------------------------------------------------------------------
# SPONSORS  (mission / purpose / vision are paraphrased summaries)
# --------------------------------------------------------------------------
SPONSORS = {
    "FCDO": dict(name="UK Foreign, Commonwealth & Development Office (Chevening)",
        mission="Give future leaders from around the world the chance to study in the UK and build lasting networks.",
        purpose="Advance UK foreign-policy and development goals by investing in emerging leaders.",
        vision="A global community of influential alumni driving positive change in their countries."),
    "CSC_UK": dict(name="Commonwealth Scholarship Commission in the UK",
        mission="Fund talented people from Commonwealth countries who could not otherwise afford UK study.",
        purpose="Support development by training people who return to contribute at home.",
        vision="Commonwealth alumni acting as catalysts for sustainable development."),
    "RHODES": dict(name="The Rhodes Trust",
        mission="Select and support exceptional young people to study at Oxford and serve the world.",
        purpose="Develop principled leaders committed to the common good.",
        vision="A global fellowship of leaders who 'fight the world's fight'."),
    "GATES": dict(name="Gates Cambridge Trust",
        mission="Build a global network of future leaders committed to improving others' lives.",
        purpose="Fund outstanding applicants from outside the UK for postgraduate study at Cambridge.",
        vision="A better world through leadership, scholarship and social commitment."),
    "EACEA": dict(name="European Commission / EACEA (Erasmus+)",
        mission="Support education, training, youth and mobility across Europe and partner countries.",
        purpose="Fund joint, internationally-recognised Master's programmes with full scholarships.",
        vision="A European Education Area where learners move and cooperate freely."),
    "DAAD": dict(name="German Academic Exchange Service (DAAD)",
        mission="Fund international exchange of students and researchers.",
        purpose="Strengthen academic cooperation and global ties with Germany's universities.",
        vision="Worldwide academic networks and international understanding."),
    "SI": dict(name="Swedish Institute",
        mission="Build interest and trust in Sweden abroad and support international exchange.",
        purpose="Educate global professionals who contribute to sustainable development.",
        vision="A sustainable, open and connected world with Sweden as a partner."),
    "CAMPUSFR": dict(name="French Ministry for Europe & Foreign Affairs / Campus France",
        mission="Promote French higher education and attract international talent.",
        purpose="Fund top foreign students for Master's and PhD study in France.",
        vision="France as a leading destination for international academic excellence."),
    "TPF": dict(name="Tempus Public Foundation (Hungary)",
        mission="Support international educational and scientific cooperation.",
        purpose="Offer Hungarian-government scholarships to students from partner countries.",
        vision="Hungary as a hub of international higher education cooperation."),
    "USDOS": dict(name="U.S. Department of State, Bureau of Educational & Cultural Affairs",
        mission="Increase mutual understanding between Americans and people of other countries.",
        purpose="Fund graduate study, research and teaching exchanges in the United States.",
        vision="Lasting people-to-people ties that support peace and prosperity."),
    "KHS": dict(name="Knight-Hennessy Scholars (Stanford University)",
        mission="Prepare a community of graduate students to be visionary, courageous leaders.",
        purpose="Fund any graduate degree at Stanford plus a leadership programme.",
        vision="Leaders who collaborate to address complex global challenges."),
    "CAN": dict(name="Government of Canada (Vanier CGS)",
        mission="Attract and retain world-class doctoral students.",
        purpose="Support research excellence and leadership in Canadian universities.",
        vision="Canada as a global centre of research and innovation."),
    "ROTARY": dict(name="The Rotary Foundation",
        mission="Enable Rotarians to advance world understanding, goodwill and peace.",
        purpose="Train professionals in peace-building and conflict resolution.",
        vision="People united to create lasting change in communities worldwide."),
    "MCF": dict(name="Mastercard Foundation",
        mission="Advance learning and promote financial inclusion to create prosperity.",
        purpose="Educate academically talented young people from disadvantaged backgrounds, especially in Africa.",
        vision="A world where everyone has the opportunity to learn and prosper."),
    "MRF": dict(name="Mandela Rhodes Foundation",
        mission="Build exceptional leadership in Africa.",
        purpose="Fund postgraduate study and leadership development for young Africans.",
        vision="A generation of ethical African leaders building on Nelson Mandela's legacy."),
    "AKF": dict(name="Aga Khan Foundation",
        mission="Improve quality of life through sustainable development, especially in Asia and Africa.",
        purpose="Give limited postgraduate scholarships to outstanding students from select developing countries.",
        vision="Empowered communities with access to education and opportunity."),
    "WB": dict(name="World Bank Group (Joint Japan/World Bank Graduate Scholarship Program)",
        mission="End extreme poverty and boost shared prosperity.",
        purpose="Fund development-related Master's study for professionals from developing countries.",
        vision="A world free of poverty on a livable planet."),
    "MEXT": dict(name="Ministry of Education, Culture, Sports, Science & Technology (MEXT), Japan",
        mission="Promote education, science, culture and sport in Japan.",
        purpose="Offer Japanese Government scholarships to international students.",
        vision="Friendly international relations and human-resource development through study in Japan."),
    "CSC_CN": dict(name="China Scholarship Council (CSC)",
        mission="Support exchange of students and scholars between China and other countries.",
        purpose="Administer the Chinese Government Scholarship for international students.",
        vision="Stronger educational cooperation and mutual understanding with China."),
    "NIIED": dict(name="National Institute for International Education (NIIED), Korea",
        mission="Promote international educational exchange for Korea.",
        purpose="Run the Global Korea Scholarship for foreign students.",
        vision="Korea as a hub of global talent and exchange."),
    "SCHWARZ": dict(name="Schwarzman Scholars (Tsinghua University)",
        mission="Prepare future leaders to understand China and navigate a changing world.",
        purpose="Fund a one-year master's in Global Affairs at Tsinghua.",
        vision="A global network of leaders bridging China and the world."),
    "TURK": dict(name="Presidency for Turks Abroad and Related Communities (Turkiye Scholarships)",
        mission="Strengthen ties with students and communities worldwide.",
        purpose="Fund undergraduate, graduate and research study in Turkiye.",
        vision="A global alumni community friendly to Turkiye."),
    "DFAT": dict(name="Australian Government DFAT (Australia Awards)",
        mission="Contribute to development needs of partner countries through study in Australia.",
        purpose="Fund long-term study and professional development for emerging leaders.",
        vision="Lasting people-to-people links and a stable, prosperous region."),
    "MFAT": dict(name="New Zealand Ministry of Foreign Affairs & Trade (Manaaki)",
        mission="Support development, trade and diplomacy through international education.",
        purpose="Fund study in New Zealand for students from developing countries.",
        vision="Graduates who contribute to sustainable development at home."),
    "BRMRE": dict(name="Brazil MRE / MEC (PEC-G)",
        mission="Promote educational and cultural cooperation with developing countries.",
        purpose="Offer undergraduate places in Brazilian public universities.",
        vision="Trained graduates who contribute to their countries' development."),
    "AMEXCID": dict(name="Mexican Agency for International Development Cooperation (AMEXCID / SRE)",
        mission="Coordinate Mexico's international cooperation.",
        purpose="Offer excellence scholarships to foreign students and researchers.",
        vision="Mexico as a partner in education and shared development."),
}

# --------------------------------------------------------------------------
# PROGRAMMES (keys: id, name, sponsor, country, continent, level, sectors,
#             req, funding, eligible, url)
# --------------------------------------------------------------------------
SPONSORS.update({
    "NCAA": dict(name="NCAA member universities (athletic scholarships)",
        mission="Support student-athletes in both academic and athletic success.",
        purpose="Universities award athletic aid to recruited student-athletes.",
        vision="Opportunity for athletes to compete, study and graduate."),
    "LOREAL": dict(name="L’Oréal Foundation & UNESCO",
        mission="Promote women in science.",
        purpose="Fund awards and fellowships for women researchers.",
        vision="A science community where women are fully represented."),
    "AFB": dict(name="American Foundation for the Blind",
        mission="Expand possibilities for people with vision loss.",
        purpose="Award scholarships to students who are blind or visually impaired.",
        vision="Equal access and opportunity for people with vision loss."),
    "UNHCR": dict(name="UNHCR (DAFI programme)",
        mission="Protect refugees and support solutions to displacement.",
        purpose="Fund refugees’ access to higher education.",
        vision="Refugees able to rebuild their lives with dignity."),
    "OXCL": dict(name="University of Oxford (Clarendon Fund)",
        mission="Attract exceptional graduate students to Oxford.",
        purpose="Fund graduate study across all subjects.",
        vision="Excellence in research and teaching."),
    "GOOG": dict(name="Google Research",
        mission="Organise information and advance computing research.",
        purpose="Support PhD students doing innovative computing research.",
        vision="Stronger research and diverse future computing leaders."),
    "ASHI": dict(name="Ashinaga Foundation",
        mission="Support the education of orphaned and disadvantaged young people.",
        purpose="Bring African students to universities worldwide for study.",
        vision="Graduates who return to help rebuild Africa."),
    "MSCA": dict(name="European Commission (Marie Sklodowska-Curie Actions)",
        mission="Support researchers’ careers, training and mobility.",
        purpose="Fund funded doctoral and postdoctoral positions across Europe.",
        vision="Europe as a leading research and innovation hub."),
    "HUMB": dict(name="Alexander von Humboldt Foundation",
        mission="Promote academic cooperation between researchers worldwide and Germany.",
        purpose="Offer research fellowships in Germany.",
        vision="A lifelong network of Humboldtians."),
    "RGC": dict(name="Research Grants Council, Hong Kong",
        mission="Fund research and nurture research talent in Hong Kong.",
        purpose="Run the Hong Kong PhD Fellowship Scheme.",
        vision="Hong Kong as a regional research hub."),
    "ASTAR": dict(name="A*STAR (Singapore)",
        mission="Advance science and technology for economic and social benefit.",
        purpose="Fund international PhD students through SINGA.",
        vision="An innovation-driven Singapore."),
    "EGF": dict(name="Equity Group Foundation (Wings to Fly)",
        mission="Transform lives through education, entrepreneurship and health.",
        purpose="Fund secondary school for bright but needy Kenyan students.",
        vision="Prosperous, empowered communities."),
    "HELB": dict(name="Higher Education Loans Board (Kenya)",
        mission="Provide affordable financing for higher education.",
        purpose="Offer loans, bursaries and scholarships to Kenyan students.",
        vision="Access to higher education for all eligible Kenyans."),
    "RISJ": dict(name="Reuters Institute for the Study of Journalism",
        mission="Explore the future of journalism worldwide.",
        purpose="Host fellowships for mid-career journalists at Oxford.",
        vision="Stronger, more trusted journalism."),
})

def P(id, name, sponsor, country, continent, level, sectors, req, funding, eligible, url):
    return dict(id=id, name=name, sponsor=sponsor, country=country, continent=continent,
                level=level, sectors=sectors, requirements=req, funding=funding,
                eligible=eligible, url=url)

SEED = [
    P("chevening", "Chevening Scholarships", "FCDO", "United Kingdom", "Europe", "Master's (1 year)",
      ["All fields", "Leadership", "Public policy"],
      ["Citizen of a Chevening-eligible country", "Undergraduate degree", "At least 2 years' work experience",
       "Three UK course choices", "Return home for 2 years after the award"],
      "Fully funded", "160+ countries", "https://www.chevening.org"),
    P("cscuk", "Commonwealth Scholarships", "CSC_UK", "United Kingdom", "Europe", "Master's / PhD",
      ["Development", "Science & Technology", "Health", "Governance"],
      ["Commonwealth citizen from an eligible low/middle-income country", "Strong academic record",
       "Cannot otherwise afford UK study", "Nomination or direct application depending on track"],
      "Fully funded", "Commonwealth countries", "https://cscuk.fcdo.gov.uk"),
    P("rhodes", "Rhodes Scholarship", "RHODES", "United Kingdom", "Europe", "Postgraduate (Oxford)",
      ["All fields", "Leadership", "Public service"],
      ["Constituency-based eligibility", "Outstanding academics", "Leadership and service record",
       "Age limits apply"],
      "Fully funded", "Selected countries/regions", "https://www.rhodeshouse.ox.ac.uk/scholarships/"),
    P("gates", "Gates Cambridge Scholarship", "GATES", "United Kingdom", "Europe", "Master's / PhD",
      ["All fields", "Global health", "Sustainability"],
      ["Non-UK citizen", "Offer to study at Cambridge", "Academic excellence",
       "Commitment to improving others' lives"],
      "Fully funded", "Non-UK citizens", "https://www.gatescambridge.org"),
    P("erasmusmundus", "Erasmus Mundus Joint Masters", "EACEA", "Multiple EU countries", "Europe", "Master's (joint)",
      ["Engineering", "Sciences", "Humanities", "Social sciences", "Environment"],
      ["Apply to the individual consortium", "Bachelor's degree", "Language requirements per programme",
       "Study in at least 2 European countries"],
      "Fully funded (tuition, travel, living)", "Worldwide", "https://erasmus-plus.ec.europa.eu"),
    P("daad", "DAAD Scholarships", "DAAD", "Germany", "Europe", "Master's / PhD / Research",
      ["Engineering", "Development", "Sciences", "Public policy", "Arts"],
      ["Degree with strong grades", "Work experience for some programmes",
       "Language certificate (English/German)", "Motivation and study plan"],
      "Monthly stipend + fees/travel (varies)", "Worldwide / development countries", "https://www.daad.de/en/"),
    P("si", "Swedish Institute Scholarships for Global Professionals", "SI", "Sweden", "Europe", "Master's",
      ["Sustainability", "Technology", "Public policy", "Social sciences"],
      ["Citizen of an eligible country", "Admission to a Swedish master's",
       "3,000 hours work or leadership experience", "Leadership potential"],
      "Fully funded", "Eligible low/middle-income countries", "https://si.se/en/apply/scholarships/"),
    P("eiffel", "Eiffel Excellence Scholarship", "CAMPUSFR", "France", "Europe", "Master's / PhD",
      ["Engineering", "Law", "Economics", "Political science"],
      ["Nomination by a French higher-education institution", "Age limits (Master's under 30, PhD under 35)",
       "Non-French nationality"],
      "Monthly allowance + travel + insurance", "Worldwide", "https://www.campusfrance.org"),
    P("hungary", "Stipendium Hungaricum", "TPF", "Hungary", "Europe", "Bachelor / Master / PhD",
      ["All fields", "Engineering", "Medicine"],
      ["Nomination via home-country authority", "Meet admission criteria of the host university",
       "English or Hungarian proficiency"],
      "Tuition + stipend + housing support", "Partner countries", "https://stipendiumhungaricum.hu/"),
    P("fulbright", "Fulbright Foreign Student Program", "USDOS", "United States", "North America", "Master's / PhD",
      ["All fields", "STEM", "Public policy", "Arts"],
      ["Citizen of a participating country", "Bachelor's degree", "English proficiency",
       "Apply via local Fulbright commission/embassy", "Return home after study (J-1 rules)"],
      "Usually fully funded", "160+ countries", "https://fulbrightprogram.org"),
    P("khs", "Knight-Hennessy Scholars", "KHS", "United States", "North America", "Graduate (any Stanford degree)",
      ["All fields", "Leadership"],
      ["Bachelor's degree within last 8 years", "Apply to Stanford graduate programme too",
       "Leadership and civic commitment"],
      "Fully funded", "Worldwide", "https://knight-hennessy.stanford.edu"),
    P("vanier", "Vanier Canada Graduate Scholarships", "CAN", "Canada", "North America", "PhD",
      ["Health", "Natural sciences", "Social sciences", "Engineering"],
      ["Nomination by a Canadian university", "Pursuing a doctoral degree", "Leadership + research excellence"],
      "CAD 50,000/year for 3 years", "Canadian & international students", "https://vanier.gc.ca"),
    P("amexcid", "Mexican Government Scholarships for Foreigners", "AMEXCID", "Mexico", "North America",
      "Master's / PhD / Research stay", ["All fields", "Arts", "Social sciences"],
      ["Non-Mexican citizen", "Admission or invitation from a Mexican institution", "Spanish proficiency usually required"],
      "Monthly stipend (varies)", "Partner countries", "https://www.gob.mx/amexcid"),
    P("mext", "MEXT Japanese Government Scholarship", "MEXT", "Japan", "Asia", "Undergraduate / Master's / PhD",
      ["Science & Technology", "Humanities", "Medicine", "Engineering"],
      ["Apply via Japanese embassy or university recommendation", "Age and grade requirements",
       "Strong academic record"],
      "Fully funded", "Worldwide", "https://www.studyinjapan.go.jp/en/"),
    P("csc_cn", "Chinese Government Scholarship (CSC)", "CSC_CN", "China", "Asia", "Bachelor / Master / PhD",
      ["All fields", "Engineering", "Medicine", "Chinese studies"],
      ["Non-Chinese citizen in good health", "Academic transcripts and study plan", "Recommendation letters",
       "Language requirements per programme"],
      "Fully funded (tuition, housing, stipend)", "Worldwide", "https://www.campuschina.org"),
    P("gks", "Global Korea Scholarship (GKS)", "NIIED", "South Korea", "Asia", "Bachelor / Master / PhD",
      ["Engineering", "Sciences", "Humanities", "Korean studies"],
      ["Non-Korean citizen", "Age and GPA thresholds", "Apply via embassy or university track"],
      "Fully funded + language year", "Worldwide", "https://www.studyinkorea.go.kr"),
    P("schwarzman", "Schwarzman Scholars", "SCHWARZ", "China", "Asia", "Master's (1 year)",
      ["Global affairs", "Leadership", "Public policy"],
      ["Bachelor's degree", "Age 18-28 (typical)", "English proficiency", "Leadership record"],
      "Fully funded", "Worldwide", "https://www.schwarzmanscholars.org"),
    P("turkiye", "Turkiye Burslari", "TURK", "Turkiye", "Asia", "Bachelor / Master / PhD",
      ["All fields", "Engineering", "Islamic studies", "Social sciences"],
      ["Non-Turkish citizen", "Age limits by level", "Academic grade thresholds", "Apply online"],
      "Fully funded (tuition, housing, stipend)", "Worldwide", "https://turkiyeburslari.gov.tr"),
    P("mcf", "Mastercard Foundation Scholars Program", "MCF", "Multiple African countries", "Africa",
      "Undergraduate / Master's", ["Leadership", "Technology", "Agriculture", "Health", "Business"],
      ["Young African with academic promise", "Financial need", "Commitment to give back",
       "Apply to each partner university's programme"],
      "Fully funded + mentoring", "Africans", "https://mastercardfdn.org/all/scholars/"),
    P("mandelarhodes", "Mandela Rhodes Scholarship", "MRF", "South Africa", "Africa", "Honours / Master's",
      ["Leadership", "All fields"],
      ["African citizen", "Strong academic record", "Leadership and community service",
       "Age typically 19-29"],
      "Fully funded", "African citizens", "https://www.mandelarhodes.org"),
    P("ausaward", "Australia Awards Scholarships", "DFAT", "Australia", "Oceania", "Master's / PhD",
      ["Development", "Health", "Agriculture", "Governance", "Infrastructure"],
      ["Citizen of an eligible partner country", "Meet admission to an Australian university",
       "Return home for 2 years", "Apply via country-specific process"],
      "Fully funded", "Indo-Pacific, Africa, Middle East", "https://www.australiaawards.gov.au"),
    P("manaaki", "Manaaki New Zealand Scholarships", "MFAT", "New Zealand", "Oceania", "Master's / PhD",
      ["Development", "Agriculture", "Renewable energy", "Governance"],
      ["Citizen of an eligible developing country", "Offer of place at NZ institution",
       "Work experience", "Commitment to return home"],
      "Fully funded", "Developing countries", "https://www.mfat.govt.nz/en/aid-and-development/scholarships/"),
    P("pecg", "PEC-G Undergraduate Exchange", "BRMRE", "Brazil", "South America", "Undergraduate",
      ["All fields"],
      ["Citizen of a partner developing country", "Secondary school completion", "Portuguese proficiency exam (Celpe-Bras)",
       "Apply via home-country Brazilian embassy"],
      "Tuition-free public university", "Partner countries", "https://www.gov.br/mre/"),
    P("rotary", "Rotary Peace Fellowships", "ROTARY", "Multiple (peace centres worldwide)", "Global / Multi-region",
      "Master's / Professional certificate", ["Peace & conflict", "Development", "Public policy"],
      ["Strong commitment to peace", "Bachelor's degree", "3+ years related experience (master's)",
       "Language skills"],
      "Fully funded", "Worldwide", "https://www.rotary.org/en/our-programs/peace-fellowships"),
    P("aga_khan", "Aga Khan Foundation International Scholarship", "AKF", "Multiple host countries", "Global / Multi-region",
      "Postgraduate", ["Development", "Education", "Health", "Arts"],
      ["Citizen of eligible countries", "Outstanding academics", "No other funding available",
       "Admitted to a Master's/PhD"],
      "50% grant + 50% loan", "Selected developing countries", "https://the.akdn/en/how-we-work/our-agencies/aga-khan-foundation"),
    P("jjwbgsp", "Joint Japan/World Bank Graduate Scholarship", "WB", "Multiple host universities", "Global / Multi-region",
      "Master's", ["Development", "Economics", "Public health", "Environment"],
      ["Citizen of a World Bank member developing country", "Work experience in development",
       "Admission to an approved programme", "Return home after study"],
      "Fully funded", "Developing countries", "https://www.worldbank.org/en/programs/scholarships"),
    P("ncaa", "NCAA Athletic Scholarships", "NCAA", "United States", "North America", "Undergraduate (athletic)",
      ["Sports", "All fields"],
      ["Recruited by a college coach", "Meet NCAA academic eligibility", "Register with the NCAA Eligibility Center"],
      "Full or partial athletic aid", "Student-athletes worldwide", "https://www.ncaa.org"),
    P("hkpfs", "Hong Kong PhD Fellowship Scheme", "RGC", "Hong Kong", "Asia", "PhD",
      ["Science & Technology", "Engineering", "Humanities", "Business"],
      ["Outstanding academic record", "Research potential", "Apply to a Hong Kong university"],
      "Stipend + conference and travel allowance", "Worldwide", "https://cerg1.ugc.edu.hk/hkpfs/"),
    P("singa", "Singapore International Graduate Award (SINGA)", "ASTAR", "Singapore", "Asia", "PhD",
      ["Science & Technology", "Engineering", "Biomedical"],
      ["Strong first degree", "English proficiency", "Research proposal"],
      "Fully funded", "Worldwide", "https://www.a-star.edu.sg"),
    P("wings", "Wings to Fly (Equity Group Foundation)", "EGF", "Kenya", "Africa", "Secondary school",
      ["All fields", "Leadership"],
      ["Kenyan student with a strong KCPE result", "Demonstrated financial need", "Apply through a local Equity branch"],
      "Fully funded secondary school", "Kenyan students", "https://equitygroupfoundation.com"),
    P("helb", "HELB Loans, Bursaries and Scholarships", "HELB", "Kenya", "Africa", "Undergraduate / Diploma / TVET",
      ["All fields", "TVET"],
      ["Kenyan citizen admitted to a recognised institution", "Apply online", "Financial need assessed"],
      "Partial support (loan and bursary)", "Kenyan students", "https://www.helb.co.ke"),
    P("clarendon", "Clarendon Scholarships (Oxford)", "OXCL", "United Kingdom", "Europe", "Master's / PhD",
      ["All fields", "Research"],
      ["Offer or application to an Oxford graduate course", "Outstanding academics", "Considered automatically on applying"],
      "Fully funded", "Worldwide", "https://www.ox.ac.uk/clarendon"),
    P("reuters", "Reuters Institute Journalist Fellowship", "RISJ", "United Kingdom", "Europe", "Fellowship (mid-career)",
      ["Journalism", "Media"],
      ["Working journalist with several years’ experience", "English proficiency", "Research project proposal"],
      "Fellowship with funding", "Journalists worldwide", "https://reutersinstitute.politics.ox.ac.uk"),
    P("msca", "Marie Skłodowska-Curie Actions", "MSCA", "Multiple EU countries", "Europe", "PhD / Postdoctoral",
      ["Research", "Science & Technology", "Humanities"],
      ["Apply to advertised doctoral or postdoc positions", "Mobility rule: not long resident in host country", "Relevant degree"],
      "Salary and mobility allowances", "Worldwide", "https://marie-sklodowska-curie-actions.ec.europa.eu"),
    P("humboldt", "Humboldt Research Fellowship", "HUMB", "Germany", "Europe", "Postdoctoral / Experienced researcher",
      ["Research", "All fields"],
      ["Doctorate completed", "Host researcher in Germany", "Research proposal"],
      "Monthly fellowship + allowances", "Worldwide", "https://www.humboldt-foundation.de"),
    P("afb", "AFB Scholarships", "AFB", "United States", "North America", "Undergraduate / Graduate",
      ["Disability inclusion", "Arts", "Education"],
      ["Legally blind", "US residency or citizenship", "Enrolled in post-secondary study"],
      "One-time awards", "US residents", "https://www.afb.org"),
    P("loreal", "L’Oréal-UNESCO For Women in Science", "LOREAL", "Multiple (global programme)", "Global / Multi-region",
      "Postdoctoral / Fellowship", ["Life sciences", "Physical sciences", "Mathematics"],
      ["Woman researcher", "Doctoral or postdoctoral level", "Apply through national or regional programme"],
      "Fellowship award", "Women scientists", "https://www.forwomeninscience.com"),
    P("dafi", "DAFI Refugee Scholarship", "UNHCR", "Multiple host countries", "Global / Multi-region",
      "Undergraduate", ["All fields"],
      ["Registered refugee", "Secondary school completion", "Admission to a local university"],
      "Tuition + living support", "Refugees", "https://www.unhcr.org"),
    P("ashinaga", "Ashinaga Africa Initiative", "ASHI", "Multiple host countries", "Global / Multi-region",
      "Undergraduate", ["Leadership", "All fields"],
      ["Young African with academic promise", "Financial need or orphaned status", "Leadership potential"],
      "Fully funded", "Africans", "https://ashinaga.org"),
    P("googlephd", "Google PhD Fellowship", "GOOG", "Multiple (global programme)", "Global / Multi-region",
      "PhD", ["Computer science", "AI", "Engineering"],
      ["Enrolled in a PhD programme", "Nomination by university", "Research area aligned with Google topics"],
      "Stipend + conference travel", "PhD students in eligible countries", "https://research.google/programs-and-events/phd-fellowship/"),
]

# --------------------------------------------------------------------------
# BENEFITS per programme id (general summaries; packages change every cycle,
# so confirm exact amounts on the official page). Custom entries may supply
# their own "benefits": [...] list, which overrides this table.
# --------------------------------------------------------------------------
BENEFITS = {
    "chevening": ["Full tuition fees", "Monthly living stipend", "Return economy airfare to the UK",
                  "Travel/arrival allowance and visa costs covered", "Thesis/departure allowances",
                  "Chevening networking events and lifelong alumni community"],
    "cscuk": ["Tuition fees paid", "Monthly living stipend", "Airfare to and from the UK",
              "Thesis grant", "Warm-clothing and arrival allowances", "Possible family allowance on some awards"],
    "rhodes": ["Full Oxford tuition and college fees", "Annual living stipend", "Airfare to Oxford and back",
               "Visa and health-surcharge support", "Leadership programming and the Rhodes community"],
    "gates": ["Full Cambridge University and college fees", "Maintenance allowance", "Airfare costs",
              "Visa and health-surcharge support", "Discretionary funding and a leadership programme"],
    "erasmusmundus": ["Tuition and participation costs", "Monthly living allowance", "Travel and installation costs",
                      "Study in two or more European countries", "Joint or double degree recognised internationally"],
    "daad": ["Monthly stipend", "Travel allowance", "Health, accident and liability insurance",
             "Possible tuition support and rent subsidy", "German-language course funding in some programmes",
             "Family allowance in some cases"],
    "si": ["Full tuition fees", "Monthly living allowance", "Travel grant", "Insurance coverage",
           "Membership of the Swedish Institute alumni network and leadership events"],
    "eiffel": ["Monthly allowance", "International travel", "Health insurance", "Cultural activities",
               "Housing support in some cases"],
    "hungary": ["Tuition-free study", "Monthly stipend", "Accommodation (dormitory or housing contribution)",
                "Medical insurance"],
    "fulbright": ["Tuition and fees (varies by award)", "Living stipend", "Round-trip airfare",
                  "Health insurance", "Orientation and Fulbright alumni network"],
    "khs": ["Full Stanford tuition", "Living stipend", "Travel and some other costs", "Leadership development programme",
            "Residential community at Stanford"],
    "vanier": ["Annual award for up to three years", "Prestige and research-career boost", "Leadership training and networking"],
    "amexcid": ["Monthly stipend", "Medical insurance", "Tuition waiver in some programmes", "Spanish-language support in some cases"],
    "mext": ["Tuition waived", "Monthly allowance", "Round-trip airfare", "Japanese-language training year where required",
             "Support in finding accommodation"],
    "csc_cn": ["Tuition fees waived", "On-campus housing or housing allowance", "Monthly living allowance",
               "Comprehensive medical insurance", "Chinese-language preparation where required"],
    "gks": ["Tuition covered", "Monthly allowance", "Round-trip airfare", "One-year Korean-language training",
            "Medical insurance and settlement allowance", "Research/thesis support"],
    "schwarzman": ["Full tuition", "Room and board", "Round-trip travel", "Health insurance", "Study and travel stipend",
                   "Leadership curriculum and global network"],
    "turkiye": ["Tuition covered", "Monthly stipend", "University or dormitory housing", "Health insurance",
                "One-year Turkish-language course", "Round-trip airfare"],
    "mcf": ["Tuition and fees", "Accommodation and meals", "Books and learning materials", "Computer/laptop and stipend",
            "Mentoring and leadership development", "Pay-it-forward alumni network", "Internship and career support"],
    "mandelarhodes": ["Tuition and fees", "Accommodation", "Living allowance", "Leadership programme and mentoring",
                      "Lifelong fellowship community"],
    "ausaward": ["Full tuition", "Return air travel", "Establishment allowance", "Fortnightly contribution to living expenses",
                 "Overseas Student Health Cover", "Introductory academic program and reintegration support"],
    "manaaki": ["Tuition fees", "Living allowance", "Return airfare", "Establishment allowance",
                "Health and travel insurance", "Pastoral support"],
    "pecg": ["Tuition-free education at Brazilian public universities", "Pathway to a full undergraduate degree",
             "Possible student assistance via the host university"],
    "rotary": ["Tuition and fees", "Room and board", "Round-trip transportation", "Internship/field experience funding",
               "Rotary network of club mentors"],
    "aga_khan": ["Partial grant covering a portion of costs", "Access to top universities", "Alumni community"],
    "jjwbgsp": ["Tuition fees", "Round-trip airfare", "Monthly subsistence stipend", "Health insurance",
                "Travel allowance", "World Bank network and career exposure"],
}

BENEFITS.update({
    "ncaa": ["Tuition and fees (full or partial)", "Room and board", "Books", "Athletic facilities and coaching"],
    "hkpfs": ["Monthly stipend", "Conference and research travel allowance", "Research support from a top HK university"],
    "singa": ["Tuition and fees", "Monthly stipend", "Airfare grant", "One-time settling-in allowance"],
    "wings": ["Full secondary school fees", "Books and uniforms", "Mentoring and leadership training", "Holiday programme"],
    "helb": ["Loan towards tuition and upkeep", "Bursaries for vulnerable students", "Flexible repayment after graduation"],
    "clarendon": ["Full tuition and college fees", "Living stipend", "Oxford college membership"],
    "reuters": ["Funding towards fees and living costs", "Oxford research environment", "Global journalist network"],
    "msca": ["Salary with social security", "Mobility and family allowances", "Training and secondments"],
    "humboldt": ["Monthly stipend", "Research and family allowances", "German-language course", "Lifelong Humboldt network"],
    "afb": ["Cash award towards study costs", "Recognition and AFB network"],
    "loreal": ["Fellowship funding", "Visibility and mentoring", "International science network"],
    "dafi": ["Tuition", "Living allowance", "Books and materials", "Academic and psychosocial support"],
    "ashinaga": ["Tuition and living costs", "Travel and visa costs", "Leadership programme and counselling"],
    "googlephd": ["Annual stipend", "Tuition support", "Google research mentor", "Conference travel"],
})

TYPES = {
    "chevening": ["Government", "Leadership", "Merit-based"], "cscuk": ["Government", "Need-based", "Merit-based"],
    "rhodes": ["Foundation / NGO", "University", "Leadership", "Merit-based"],
    "gates": ["Foundation / NGO", "University", "Leadership", "Merit-based"],
    "erasmusmundus": ["Government", "Merit-based"], "daad": ["Government", "Research / Fellowship", "Merit-based"],
    "si": ["Government", "Leadership"], "eiffel": ["Government", "Merit-based"], "hungary": ["Government"],
    "fulbright": ["Government", "Research / Fellowship", "Merit-based"], "khs": ["University", "Leadership", "Merit-based"],
    "vanier": ["Government", "Research / Fellowship", "Merit-based"], "amexcid": ["Government"],
    "mext": ["Government", "Merit-based"], "csc_cn": ["Government"], "gks": ["Government"],
    "schwarzman": ["University", "Leadership"], "turkiye": ["Government"],
    "mcf": ["Foundation / NGO", "Need-based", "Leadership"], "mandelarhodes": ["Foundation / NGO", "Leadership"],
    "ausaward": ["Government"], "manaaki": ["Government"], "pecg": ["Government", "Need-based"],
    "rotary": ["Foundation / NGO", "Research / Fellowship"], "aga_khan": ["Foundation / NGO", "Need-based"],
    "jjwbgsp": ["Government"],
    "ncaa": ["Sports", "University"], "hkpfs": ["Government", "Research / Fellowship"],
    "singa": ["Government", "Research / Fellowship"], "wings": ["Foundation / NGO", "Need-based", "Secondary school"],
    "helb": ["Government", "Loan / Bursary", "Need-based"], "clarendon": ["University", "Merit-based"],
    "reuters": ["University", "Research / Fellowship"], "msca": ["Government", "Research / Fellowship"],
    "humboldt": ["Foundation / NGO", "Research / Fellowship"], "afb": ["Disability", "Foundation / NGO", "Need-based"],
    "loreal": ["Women", "Corporate", "Research / Fellowship"], "dafi": ["Refugee", "Need-based", "Foundation / NGO"],
    "ashinaga": ["Foundation / NGO", "Need-based", "Leadership"], "googlephd": ["Corporate", "Research / Fellowship"],
}

# Google News RSS queries used to discover fresh openings every day
NEWS_QUERIES = {
    "Africa": "fully funded scholarship Africa students",
    "Asia": "fully funded scholarship Asia universities",
    "Europe": "fully funded scholarship Europe international students",
    "North America": "scholarship international students USA Canada",
    "South America": "scholarship international students Brazil Chile Argentina",
    "Oceania": "scholarship Australia New Zealand international students",
    "Global / Multi-region": "international scholarship deadline open applications",
}

# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------
def db():
    c = sqlite3.connect(DB_PATH)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS programmes(id TEXT PRIMARY KEY, data TEXT);
    CREATE TABLE IF NOT EXISTS checks(id TEXT PRIMARY KEY, hash TEXT, deadline_hint TEXT,
        status TEXT, checked_at TEXT, changed_at TEXT);
    CREATE TABLE IF NOT EXISTS news(link TEXT PRIMARY KEY, title TEXT, source TEXT,
        published TEXT, continent TEXT, first_seen TEXT);
    """)
    return c

def load_programmes(c):
    items = list(SEED)
    if CUSTOM.exists():
        try:
            extra = json.loads(CUSTOM.read_text(encoding="utf-8"))
            for e in extra.get("sponsors", {}).items() if isinstance(extra, dict) else []:
                SPONSORS[e[0]] = e[1]
            items += extra.get("programmes", []) if isinstance(extra, dict) else extra
        except Exception as e:
            print("custom_scholarships.json ignored:", e)
    for p in items:
        c.execute("INSERT OR REPLACE INTO programmes VALUES(?,?)", (p["id"], json.dumps(p)))
    c.commit()
    return items

# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------
def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(2_000_000)
        return raw.decode(r.headers.get_content_charset() or "utf-8", "replace")

def page_text(raw):
    raw = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()

DATE = r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
DEADLINE_RE = re.compile(r"(?i)(deadline|closing date|apply by|applications? close[sd]?|closes?)[^.]{0,60}?" + DATE)

def deadline_hint(text):
    m = DEADLINE_RE.search(text)
    return m.group(2) if m else ""

def check_programme(c, p):
    now = datetime.utcnow().isoformat(timespec="seconds")
    old = c.execute("SELECT hash, changed_at FROM checks WHERE id=?", (p["id"],)).fetchone()
    try:
        text = page_text(fetch(p["url"]))
        h = hashlib.sha256(text[:60000].encode()).hexdigest()
        hint = deadline_hint(text)
        changed = old[1] if old else None
        if old and old[0] != h:
            changed = now
        c.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?,?,?,?)", (p["id"], h, hint, "ok", now, changed))
    except Exception as e:
        prev = old or (None, None)
        c.execute("INSERT OR REPLACE INTO checks(id,hash,deadline_hint,status,checked_at,changed_at) "
                  "VALUES(?,?,COALESCE((SELECT deadline_hint FROM checks WHERE id=?),''),?,?,?)",
                  (p["id"], prev[0], p["id"], "unreachable: " + type(e).__name__, now, prev[1]))
    c.commit()

def refresh_news(c):
    now = datetime.utcnow().isoformat(timespec="seconds")
    for continent, q in NEWS_QUERIES.items():
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:30d") + "&hl=en&gl=US&ceid=US:en"
        try:
            root = ET.fromstring(fetch(url))
        except Exception as e:
            print(f"  news feed failed for {continent}: {type(e).__name__}")
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            src = (it.findtext("source") or "").strip()
            try:
                pub = parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%d")
            except Exception:
                pub = now[:10]
            if link and re.search(r"(?i)scholar|fellowship|grant|bursar", title):
                c.execute("INSERT OR IGNORE INTO news VALUES(?,?,?,?,?,?)", (link, title, src, pub, continent, now))
        time.sleep(1)
    cutoff = (datetime.utcnow() - timedelta(days=45)).strftime("%Y-%m-%d")
    c.execute("DELETE FROM news WHERE published < ?", (cutoff,))
    c.commit()

# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
E = html.escape

def build_records(c, items):
    checks = {r[0]: r for r in c.execute("SELECT id,deadline_hint,status,checked_at,changed_at FROM checks")}
    out = []
    for p in items:
        ck = checks.get(p["id"])
        s = SPONSORS.get(p["sponsor"], dict(name=p["sponsor"], mission="", purpose="", vision=""))
        ben = p.get("benefits") or BENEFITS.get(p["id"], [])
        typ = p.get("types") or TYPES.get(p["id"], [])
        out.append({**p, "benefits": ben, "types": typ, "sponsor_name": s["name"], "mission": s["mission"], "purpose": s["purpose"],
                    "vision": s["vision"],
                    "deadline_hint": ck[1] if ck else "", "status": ck[2] if ck else "not checked yet",
                    "last_checked": ck[3] if ck else "", "page_changed": ck[4] if ck else ""})
    return out

def card(r):
    blob = " ".join([r["name"], r["country"], r["level"], r["sponsor_name"], " ".join(r["sectors"]),
                     " ".join(r["requirements"]), " ".join(r.get("benefits", [])), " ".join(r.get("types", []))]).lower()
    chips = "".join(f'<span class="chip">{E(s)}</span>' for s in r["sectors"])
    tchips = "".join(f'<span class="chip type">{E(t)}</span>' for t in r.get("types", []))
    reqs = "".join(f"<li>{E(x)}</li>" for x in r["requirements"])
    bens = "".join(f"<li>{E(x)}</li>" for x in r.get("benefits", [])) or "<li>See official page</li>"
    dl = f'<b>Deadline hint from page:</b> {E(r["deadline_hint"])}' if r["deadline_hint"] else "<b>Deadline:</b> check official page"
    chg = f' &middot; page changed {E(r["page_changed"][:10])}' if r["page_changed"] else ""
    chk = f'Checked {E(r["last_checked"][:10])} ({E(r["status"])}){chg}' if r["last_checked"] else "Not checked yet"
    return f"""<article class="card" data-s="{E(blob)}">
  <h4><a href="{E(r['url'])}" target="_blank" rel="noopener">{E(r['name'])}</a></h4>
  <p class="meta">{E(r['level'])} &middot; {E(r['funding'])} &middot; Eligible: {E(r['eligible'])}</p>
  <div>{tchips}{chips}</div>
  <h5>Benefits</h5><ul class="ben">{bens}</ul>
  <h5>Requirements</h5><ul>{reqs}</ul>
  <h5>Sponsor: {E(r['sponsor_name'])}</h5>
  <p><b>Mission:</b> {E(r['mission'])}<br><b>Purpose:</b> {E(r['purpose'])}<br><b>Vision:</b> {E(r['vision'])}</p>
  <p class="meta">{dl}<br>{chk}</p>
</article>"""

TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Global Scholarship Tracker</title>
<style>
:root{--bg:#fff;--fg:#1a1a1a;--mut:#666;--card:#f6f6f4;--line:#ddd;--acc:#0b6b4f}
@media(prefers-color-scheme:dark){:root{--bg:#141414;--fg:#eee;--mut:#9a9a9a;--card:#1f1f1f;--line:#333;--acc:#4cc9a0}}
body{margin:0;font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);padding:16px;max-width:1100px;margin:auto}
h1{margin:.2em 0}h2{border-bottom:2px solid var(--acc);padding-bottom:4px;margin-top:1.6em}
h3{margin:1.2em 0 .4em;color:var(--acc)}h4{margin:0 0 4px;font-size:1.05em}h5{margin:.8em 0 .2em;font-size:.9em}
a{color:var(--acc)}.meta{color:var(--mut);font-size:.88em;margin:.2em 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.chip{display:inline-block;border:1px solid var(--acc);color:var(--acc);border-radius:99px;padding:0 8px;margin:2px 3px 2px 0;font-size:.8em}
ul{margin:.2em 0;padding-left:1.2em}input{width:100%;box-sizing:border-box;padding:10px;font-size:1em;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg)}
.news li{margin:.3em 0}
.chip.type{background:var(--acc);color:#fff}
.ben li::marker{color:var(--acc)}
</style></head><body>
<h1>Global Scholarship Tracker</h1>
<p class="meta">Updated __STAMP__ &middot; __COUNT__ programmes. Mission/purpose/vision are paraphrased; always confirm requirements and deadlines on the official page.</p>
<input id="q" placeholder="Filter by country, sector, level, sponsor, requirement...">
__BODY__
<script>
const q=document.getElementById('q');
q.addEventListener('input',()=>{const t=q.value.toLowerCase();
document.querySelectorAll('.card').forEach(c=>c.style.display=c.dataset.s.includes(t)?'':'none');
document.querySelectorAll('.country').forEach(s=>s.style.display=[...s.querySelectorAll('.card')].some(c=>c.style.display!=='none')?'':'none');});
</script></body></html>"""

def export(c, items):
    recs = build_records(c, items)
    news = c.execute("SELECT title,link,source,published,continent FROM news ORDER BY published DESC").fetchall()
    parts = []
    for cont in CONTINENTS:
        rs = [r for r in recs if r["continent"] == cont]
        nws = [n for n in news if n[4] == cont][:8]
        parts.append(f"<section><h2>{E(cont)}</h2>")
        if not rs:
            parts.append('<p class="meta">No programmes listed yet. Add some in custom_scholarships.json.</p>')
        for country in sorted({r["country"] for r in rs}):
            cards = "".join(card(r) for r in rs if r["country"] == country)
            parts.append(f'<div class="country"><h3>{E(country)}</h3><div class="grid">{cards}</div></div>')
        if nws:
            li = "".join(f'<li><a href="{E(n[1])}" target="_blank" rel="noopener">{E(n[0])}</a> '
                         f'<span class="meta">{E(n[2])} &middot; {E(n[3])}</span></li>' for n in nws)
            parts.append(f'<h3>Fresh openings and news (auto-discovered)</h3><ul class="news">{li}</ul>')
        parts.append("</section>")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    OUT_HTML.write_text(TEMPLATE.replace("__BODY__", "\n".join(parts)).replace("__STAMP__", stamp)
                        .replace("__COUNT__", str(len(recs))), encoding="utf-8")
    OUT_JSON.write_text(json.dumps({"updated": stamp, "programmes": recs,
        "news": [dict(zip(("title", "link", "source", "published", "continent"), n)) for n in news]},
        indent=2, ensure_ascii=False), encoding="utf-8")
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Continent", "Country", "Scholarship", "Level", "Types", "Sectors", "Requirements", "Benefits", "Funding",
                    "Sponsor", "Mission", "Purpose", "Vision", "Deadline hint", "URL"])
        for r in sorted(recs, key=lambda x: (CONTINENTS.index(x["continent"]), x["country"], x["name"])):
            w.writerow([r["continent"], r["country"], r["name"], r["level"], "; ".join(r["types"]), "; ".join(r["sectors"]),
                        "; ".join(r["requirements"]), "; ".join(r["benefits"]), r["funding"], r["sponsor_name"], r["mission"],
                        r["purpose"], r["vision"], r["deadline_hint"], r["url"]])
    print(f"Wrote {OUT_HTML.name}, {OUT_JSON.name}, {OUT_CSV.name} ({len(recs)} programmes)")

# --------------------------------------------------------------------------
def run_update(fetch_live=True):
    print(datetime.now().strftime("[%Y-%m-%d %H:%M] update started"))
    c = db()
    items = load_programmes(c)
    if fetch_live:
        for i, p in enumerate(items, 1):
            print(f"  ({i}/{len(items)}) {p['name']}")
            check_programme(c, p)
            time.sleep(1)  # be polite to servers
        refresh_news(c)
    export(c, items)
    c.close()

def daemon(at):
    hh, mm = map(int, at.split(":"))
    print(f"Daemon running. Daily update at {at} local time. Ctrl+C to stop.")
    run_update()
    while True:
        now = datetime.now()
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        time.sleep((nxt - now).total_seconds())
        try:
            run_update()
        except Exception as e:
            print("Update failed:", e)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Global scholarship tracker")
    ap.add_argument("--daemon", action="store_true", help="keep running and update daily")
    ap.add_argument("--at", default="06:00", help="daily update time HH:MM (local), default 06:00")
    ap.add_argument("--no-fetch", action="store_true", help="skip network, rebuild outputs only")
    a = ap.parse_args()
    if a.daemon:
        daemon(a.at)
    else:
        run_update(fetch_live=not a.no_fetch)
