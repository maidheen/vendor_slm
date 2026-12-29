"""Understand a question however it is asked: 'en kitta vela seiyuravanga evlo peru?' = 'how many staff do I have'.

Used only when the rules did not understand a question (or sent it to another tab): the question is matched to the
nearest known question of every agent - by MEANING words (CONCEPTS: "vela seiyuravanga", "workers", "aalunga" and the
voice slip "சுத்தம்" are all `staff`) plus spelling-tolerant character n-grams - and that known question is asked to
the agent that owns it. No model, no network: pure Python, a few milliseconds.

match(text) -> Match(role, question_en, question_tg, score) or None.
"""
from __future__ import annotations

import math
import re

import config as C
from collections import Counter
from dataclasses import dataclass

try:                                                    # Tamil script -> Tanglish words when the normalizer is there
    from tanglish_normalizer import from_tamil_script as _romanize
except Exception:                                       # pragma: no cover
    _romanize = None

SURE = 0.45          # at or above: answer the known question straight away
MAYBE = 0.34         # between MAYBE and SURE: ask "did you mean ...?"

# --- meaning words ---------------------------------------------------------------------------------------------------
# (concept, pattern). Patterns run on the lower-cased question AND its Tanglish form; each hit adds the concept token.
CONCEPTS: list[tuple[str, str]] = [
    ("staff", r"\bstaffs?\b|\bsdaaps?\b|\bstaaf\w*|\bsatff\b|\bworkers?\b|\bemployees?\b|\baal(?:unga|ungal|gal|kal)\b|"
              r"\bpasanga\b|\bteam\b|\bjob\s*pa+k\w*|\bemployed\b|\bstrength\b|\bhired\s+people\b|\bvela\s*(?:sei|sey|seiy|seyy|pa+k|paar|pann)\w*|\bvelaikku\b|"
              r"\bwork(?:s|ing)?\s+(?:for|in|at|with|under)\s+(?:me|us|my|our)\b|\bpeople\s+work|"
              r"ஊழியர்\S*|பணியாளர்\S*|சுத்தம்|ச்தாஃப்\S*|ஸ்டாஃப்\S*|ஸ்டாப்\S*|வேலை\s*(?:செய்|பார்|பாக்)\S*|"
              r"வேலையாட்\S*|ஆளுங்க\S*|ஆட்கள்\S*"),
    ("count", r"\bevlo\b|\bevvalavu\b|\bevalo\b|\bethana\b|\bethanai\b|\bhow\s+(?:many|much)\b|\bcount\b|\btotal\b|"
              r"\bnumber\s+of\b|\bsize\b|எவ்வளவு\S*|எத்தனை|எவ்வளோ|மொத்த\S*"),
    ("who", r"\byaar\w*|\bwho\b|\bnames?\b|\bper\b(?!\s*day)|\bperu\b|\blist\b|யார்\S*|பெயர்\S*|பேர்"),
    ("today", r"\binn?[ai]+[iy]?ku\b|\binnaikk?u\b|\btoday\b|\btdy\b|இன்னைக்கு|இன்று|இன்னிக்கு"),
    ("present", r"\bvandh\w*|\bvanth\w*|\bvandu\w*|\bcame\b|\bcome\b|\bpresent\b|\bpirasend\b|\bshowed\s+up\b|"
                r"\bturned\s+up\b|\bduty\b|\bworking\s+today\b|வந்த\S*|வந்திருக்\S*|வந்துருக்\S*"),
    ("absent", r"\bvarala\w*|\bvaraadh\w*|\bvaradh\w*|\babsent\b|\bdid\s*n.?t\s+(?:come|turn|show)|\bskipp?\w*|"
               r"\bnot\s+(?:come|came|here)|\bmissing\b|வரல\S*|வரவில்லை|வராத\S*"),
    ("leave", r"\bleave\b|\bleeve\b|\bvidumurai\b|\blīve\b|லீவ்\S*|விடுமுறை\S*|விடுப்பு\S*"),
    ("job", r"\bjobs?\b|\bvacanc\w*|\bopenings?\b|\bhiring\b|\bvela\s*vaaipu\b|\baal\s+thed\w*|\bthedrom\b|"
            r"\bvelaikku\s+aal\b|\brecruit\w*|வேலை\s*வாய்ப்பு\S*|வேலை\s*விளம்பர\S*|ஆள்\s*தேட\S*"),
    ("applicant", r"\bapplicants?\b|\bcandidates?\b|\bapplied\b|\bapplication\w*|\bresumes?\b|விண்ணப்ப\S*"),
    ("shortlist", r"\bshort\s*list\w*|\bselect\w*|தேர்வு\S*|தேர்ந்தெடு\S*"),
    ("sales", r"\bsales?\b|\bsale\b|\bvith\w*|\bvikk\w*|\bvyabaar\w*|\bvyabaram\b|\bvyaparam\b|\bbusiness\b|"
              r"\bcollection\b|\bearn\w*|\bsambadh\w*|\bsampadh\w*|\bmake\s+(?:money|today)|\bmade\b|\bmake\b|"
              r"\b(?:kaasu|rooba\w*|rupa\w*|panam|money)\s+vandh\w*|\bmoney\s+came|\bevlo\s+(?:rooba|rupa\w*|panam)\b|\bgall?a\b|\bkall?a\s*petti\b|\brevenue\b|\bincome\b|\bturnover\b|"
              r"விற்பனை\S*|விற்ற\S*|சண்டை|வியாபார\S*|காசு\s*வந்\S*|வருமான\S*|சேல்ஸ்\S*"),
    ("bills", r"\bbills?\b|\borders?\b|\binvoices?\b|பில்\S*|ஆர்டர்\S*"),
    ("month", r"\bmaas\w*|\bmasam\b|\bmonth\w*|மாச\S*|மாத\S*"),
    ("week", r"\bvaaram\b|\bvaram\b|\bweek\w*|வாரம்\S*"),
    ("yesterday", r"\bnethu\b|\bnetru\b|\byesterday\b|நேத்து|நேற்று"),
    ("last", r"\bpona\b|\blast\b|\bprevious\b|\bmunn?a\w*|போன|கடந்த"),
    ("compare", r"\bcompare\w*|\bvs\b|\bversus\b|\bvida\b|\bbetter\b|\bworse\b|\bmoreover\b|ஒப்பிடு\S*|விட"),
    ("most", r"\badhig\w*|\bathig\w*|\bjaasthi\b|\bmost\b|\bbest\b|\btop\b|\bpopular\b|\bhot\s+cakes?\b|\bstar\b(?!s)|"
             r"\bvirumb\w*|\bfamous\b|அதிக\S*|பிரபல\S*|சிறந்த"),
    ("least", r"\bkamm?i\w*|\bleast\b|\bslow\w*|\bnot\s+selling\b|\bnobody\s+buys\b|\byaarum\s+vaang\w*|\bvaangaadh\w*|"
              r"\bpoor\w*|\bworst\b|\border\s+pann?ala\b|\bvikkala\b|கம்மி\S*|குறைவ\S*|விற்கவே\s*இல்லை|விற்கல\S*|விக்கல\S*"),
    ("dish", r"\bdish\w*|\bitems?\b|\bvariet\w*|\bfood\b|\bsaapad\w*|\bunavu\b|\bthings\b|\bproducts?\b|உணவு\S*|டிஷ்\S*|ஐட்டம்\S*"),
    ("buy", r"\bvaang\w*|\bbuy\w*|\border\s+pann\w*|\bsell\w*|\bsold\b|வாங்க\S*|விக்க\S*|விக்கு\S*"),
    ("rating", r"\bratings?\b|\brated\b|\bmarks?\b|\brating\w*|\bstars?\b|\bnenaikk?\w*|\bthink\s+(?:of|about)\b|\bopinion\b|"
               r"ரேட்டிங்\S*|ஸ்டார்\S*|மதிப்பீடு\S*"),
    ("review", r"\breviews?\b|\bfeedback\b|\bcomplain\w*|\bcomments?\b|ரிவ்யூ\S*|கருத்து\S*|புகார்\S*"),
    ("bad", r"\bbad\b|\bnegative\b|\bkurai\w*|\b1\s*star\b|குறை\s|குறைகள்|\bkevalam\w*|\bmosam\w*|\bketta\w*|\bpoor\b|\bcomplain\w*|\bworst\b|"
            r"மோசம்\S*|மோசமான|கெட்ட\S*"),
    ("pending", r"\bpending\b|\bunpaid\b|\bdue\b|\bdues\b|\bbaaki\b|\bbaki\b|\bnikk\w*|\bvaraadha\s+kaasu\b|"
                r"\bnot\s+paid\b|\bvara\s*vendiya\b|\breceivable\w*|\bpay\s+pann?ala\b|\binnum\s+(?:kaasu|pay)\b|\bowe\w*|\boutstanding\b|"
                r"நிலுவை\S*|பாக்கி\S*|கொடுக்காத\S*|தராத\S*"),
    ("salary", r"\bsalar\w*|\bsambal\w*|\bsamb\w*lam\b|\bwages?\b|\bpay\s+(?:each|my|the)\s+(?:worker|staff|employee)\w*|"
               r"\bpayroll\b|\bpay\b(?=.*\b(?:workers?|staffs?|employees?)\b)|\b(?:workers?|staffs?|employees?)\b.*\bpay\b|சம்பள\S*|ஊதிய\S*"),
    ("each", r"\beach\b|\bovvoru\w*|\byaaru\s+yaaru\w*|\bper\s+(?:person|head|staff)\b|ஒவ்வொரு\S*"),
    ("paymode", r"\bcash\b|\bupi\b|\bg\s*pay\b|\bgpay\b|\bphone\s*pe\b|\bpaytm\b|\bcard\b|\bpayment\s+(?:method|mode)\w*|"
                r"\bhow\s+did\s+customers\s+pay\b|\bpaid\s+how\b|பணமா|ரொக்க\S*|யுபிஐ"),
    ("verified", r"\bverif\w*|\bapprov\w*|\bblue\s*tick\b|\bkyc\b|\bconfirm\w*\s+(?:my\s+)?(?:shop|account|business)|"
                 r"சரிபார்\S*|அங்கீகார\S*"),
    ("plan", r"\bplan\b|\blimits?\b|\bquota\b|\bsubscription\b|\bpackage\b|\bexpir\w*|\brenew\w*|சந்தா\S*|திட்ட\S*"),
    ("walkin", r"\bwalk\s*-?\s*ins?\b|\bwalkins?\b|\bin\s+person\b|\bnera\s+(?:kadai|vandh)\w*|\bnerla\b|\bnerila\b|"
               r"\bvisited\s+the\s+shop\b|வாக்கினி|வாக்-?இன்\S*|நேரில்\S*"),
    ("order", r"\borders?\b|\bcounter\b|ஆர்டர்\S*"),
    ("follow", r"\bfollow\w*|பின்தொடர்\S*|ஃபாலோ\S*"),
    ("share", r"\bshar\w*|ஷேர்\S*|பகிர்\S*"),
    ("visit", r"\bprofile\s+(?:visit|view)\w*|\bvisits?\b|\bviews?\b|\bpaathaanga\b|\bpaarthaanga\b|பார்வை\S*"),
    ("direction", r"\bdirections?\b|\bmaps?\b|\bvazhi\s+kett\w*|\broute\b|வழி\s*கேட்\S*"),
    ("menu", r"\bmenu\b|\bmenulist\b|மெனு\S*"),
    ("offer", r"\boffers?\b|\bdiscounts?\b|\bdeals?\b|\bcombo\b|ஆஃபர்\S*|ஆபர்\S*|தள்ளுபடி\S*"),
    ("current", r"\bippo\b|\bcurrent\w*|\bnow\b|\brunning\b|\bodudh?u\b|\bactive\b|இப்போ\S*|இப்ப"),
    ("timing", r"\btimings?\b|\bhours\b|\bopen\w*|\bclos\w*|\bthira\w*|\bmood\w*|\bneram\b|\bwhat\s+time\b|"
               r"திறக்\S*|மூட\S*|நேரம்\S*"),
    ("address", r"\baddress\b|\badress\b|\blocation\b|\benga\s+irukk?u\b|\bwhere\s+is\b|\bmap\s+link\b|"
                r"முகவரி\S*|எங்க\s*இருக்\S*|எங்கே"),
    ("price", r"\bprice\w*|\brate\b|\bvilai\b|\bcost\w*|\bhow\s+much\s+is\b|\bevlo\s+(?:rs|rupa\w*)\b|விலை\S*|ரேட்"),
    ("name", r"\bname\b|\bper\s+enna\b|\bpeyar\b|\bcalled\b|பெயர்\S*|பேர்\s*என்ன"),
    ("shop", r"\bkadai\w*|\bshop\b|\bstore\b|\bbusiness\b|\brestaurant\b|\bhotel\b|கடை\S*"),
    ("category", r"\bcategor\w*|\bvagai\w*|\btypes?\s+of\s+(?:food|dish)\w*|வகை\S*"),
    ("post", r"\bposts?\b|\bposters?\b|\bvideos?\b|போஸ்ட்\S*"),
    ("resign", r"\bresign\w*|\bquit\b|\bleft\s+the\s+job\b|\bvela\s*(?:vittu|vitt)\w*|\blayoff\w*|ராஜினாமா\S*"),
    ("interview", r"\binterview\w*|நேர்காணல்\S*|இன்டர்வியூ\S*"),
]
_CONCEPTS = [(c, re.compile(p, re.I)) for c, p in CONCEPTS]

# --- the known questions -------------------------------------------------------------------------------------------
# (role, question the agent already answers, the same in Tanglish, example phrasings). The examples are seeds:
# CONCEPTS do most of the work, so new phrasings with the same meaning words land here too.
BANK: list[tuple[str, str, str, list[str]]] = [
    ("hr", "how many staff do I have", "staff evlo peru", [
        "staff evlo peru", "how many staff", "evlo per vela seiyiranga", "how many workers work for me",
        "how many employees do I have", "aalunga evlo peru irukkanga", "எத்தனை ஊழியர்கள்",
        "வேலை செய்றவங்க எத்தனை பேர்", "team la evlo per", "kadai la work panra aalunga count",
        "நம்மகிட்ட எத்தனை ஸ்டாஃப் இருக்காங்க", "நம்மிடம் எவ்வளவு ஊழியர்கள் இருக்கிறார்கள்"]),
    ("hr", "show staff list", "staff list kaattu", [
        "staff list", "staff names", "yaar yaar vela seiyiranga", "who works for me", "employees list",
        "workers names sollu", "யார் யார் வேலை செய்றாங்க", "ஊழியர் பட்டியல்", "aalunga per list", "ஊழியர்கள் பெயர் சொல்லு", "staff per sollu"]),
    ("hr", "who is present today", "inniku yaaru vandhurukanga", [
        "inniku yaar vandhaanga", "who came today", "today present staff", "inniku duty la yaaru",
        "இன்னைக்கு யார் வந்தாங்க", "who is at work today", "inniku vela ku vandhavanga"]),
    ("hr", "who is absent today", "inniku yaaru varala", [
        "inniku yaaru varala", "who is absent today", "who did not come today", "இன்னைக்கு யார் வரல",
        "today absent list", "inniku varaadha staff"]),
    ("hr", "who is on leave today", "inniku yaaru leave", [
        "inniku yaaru leave", "who is on leave", "leave la irukkuravanga", "இன்னைக்கு லீவ் யாரு"]),
    ("hr", "attendance report this month", "indha maasam attendance report", [
        "attendance report", "indha maasam yaaru evlo naal vandhaanga", "monthly attendance",
        "இந்த மாதம் வருகை", "how many days did each staff come this month"]),
    ("hr", "how many job posts", "evlo job post pottiruken", [
        "how many job posts", "evlo jobs post panniruken", "vacancies evlo", "job openings count",
        "வேலை வாய்ப்பு எத்தனை", "evlo velaikku aal thedrom", "how many jobs did I post"]),
    ("hr", "applicants list", "applicants list kaattu", [
        "applicants list", "yaar yaar apply pannanga", "who applied for the job", "விண்ணப்பதாரர்கள்",
        "candidates list kaattu"]),
    ("hr", "how many applicants are shortlisted", "evlo per shortlist aagirukanga", [
        "shortlisted count", "evlo per shortlist", "how many candidates are shortlisted",
        "select aana candidates evlo", "தேர்வு செய்யப்பட்டவர்கள் எத்தனை"]),
    ("hr", "who resigned", "yaaru resign pannanga", [
        "who resigned", "yaaru vela vittu ponanga", "who quit", "ராஜினாமா செய்தவர்கள்"]),
    ("hr", "show interview list", "interview list kaattu", [
        "interview list", "evlo interview irukku", "upcoming interviews", "நேர்காணல் பட்டியல்"]),
    ("sales", "what are my sales today", "inniku sales evlo", [
        "inniku sales evlo", "today sales", "inniku evlo vithuchu", "how much did I sell today",
        "today's collection", "இன்னைக்கு எவ்வளவு விற்பனை", "inniku business evlo", "today revenue",
        "inniku galla evlo", "how much money did I make today",
        "inniku evlo panam vandhuchu"]),
    ("sales", "sales this month", "indha maasam sales evlo", [
        "this month sales", "indha maasam evlo vithurukku", "monthly sales", "how much did I earn this month",
        "இந்த மாதம் விற்பனை", "indha month evlo sambadhichom", "maasam fulla evlo business",
        "month total sales"]),
    ("sales", "sales this week", "indha vaaram sales evlo", [
        "this week sales", "indha vaaram evlo vithuchu", "weekly sales", "இந்த வாரம் விற்பனை"]),
    ("sales", "sales yesterday", "nethu sales evlo", [
        "yesterday sales", "nethu evlo vithuchu", "how much did I sell yesterday", "நேற்று விற்பனை"]),
    ("sales", "how many bills today", "inniku evlo bills", [
        "inniku evlo bills", "how many orders today", "today bill count", "இன்னைக்கு எத்தனை பில்"]),
    ("sales", "top selling dish", "adhigam vithadhu enna", [
        "top selling dish", "best seller", "adhigama vikkura dish", "which dish sells the most",
        "most popular dish", "எது அதிகமா விக்குது", "customers adhigam vaangura item", "star dish edhu"]),
    ("sales", "least selling dish", "kammiya vithadhu enna", [
        "least selling dish", "kammiya vikkura dish", "which dish is not selling", "slow moving items",
        "எது கம்மியா விக்குது", "yaarum vaangaadha item", "worst selling dish"]),
    ("sales", "average rating", "en rating evlo", [
        "my rating", "average rating", "evlo star rating", "how are customers rating me",
        "customers enna nenaikkiranga", "எனக்கு ரேட்டிங் எவ்வளவு", "what do people think of my shop", "review la evlo star",
        "customers evlo star kudukuranga"]),
    ("sales", "show bad reviews", "bad reviews kaattu", [
        "bad reviews", "negative reviews", "kevalamana review", "customer complaints", "மோசமான ரிவ்யூ",
        "who complained", "1 star reviews"]),
    ("sales", "how many reviews", "evlo reviews irukku", [
        "how many reviews", "evlo review vandhurukku", "review count", "எத்தனை ரிவ்யூ"]),
    ("sales", "compare this month and last month", "indha maasam pona maasam compare", [
        "compare this month and last month", "pona maasatha vida indha maasam", "this month vs last month",
        "is this month better than last month", "போன மாதம் இந்த மாதம் ஒப்பிடு"]),
    ("accounting", "salary paid this month", "indha maasam evlo salary kuduthom", [
        "salary paid this month", "indha maasam sambalam evlo kuduthom", "how much salary did I pay this month",
        "இந்த மாதம் கொடுத்த சம்பளம்"]),
    ("accounting", "pending payments", "pending bills evlo", [
        "pending payments", "pending bills", "unpaid bills", "customers innum pay pannala", "money still due",
        "நிலுவை பில்கள்", "baaki kaasu evlo varanum", "நிலுவையில் உள்ள பணம்", "நிலுவை தொகை எவ்வளவு"]),
    ("accounting", "unpaid salary", "kudukkaadha salary evlo", [
        "unpaid salary", "salary baaki", "how much salary do I owe", "staff ku sambalam baaki",
        "சம்பள பாக்கி", "salary dues"]),
    ("accounting", "salary of each staff", "ovvoru staff salary", [
        "salary of each staff", "ovvoru aalukkum evlo sambalam", "staff salary list", "how much do I pay each staff",
        "ஒவ்வொருவருக்கும் சம்பளம்"]),
    ("accounting", "cash vs upi", "cash upi evlo", [
        "cash vs upi", "payment method wise", "how did customers pay", "cash la evlo upi la evlo",
        "gpay la evlo vandhuchu", "பணம் UPI எவ்வளவு"]),
    ("accounting", "subscription payment history", "subscription payment history", [
        "subscription payment history", "plan ku evlo kattiruken", "subscription payments"]),
    ("admin", "is my shop verified", "en kadai verified ah", [
        "is my shop verified", "verified ah", "account approve aagiducha", "verification status",
        "என் கடை சரிபார்க்கப்பட்டதா", "is my business approved", "blue tick kidaichucha"]),
    ("admin", "what is my plan", "en plan enna", [
        "my plan", "which subscription plan", "en plan enna", "என் சந்தா திட்டம்"]),
    ("admin", "when does my plan expire", "plan eppo expire aagum", [
        "plan expiry", "plan eppo mudiyum", "when does my subscription end", "renew eppo pannanum"]),
    ("accounting", "how many walk-ins", "evlo walk-ins", [   # walk-ins are Accounts' since c5e4970
        "how many walk-ins", "walkin count", "nerla vandha customers", "how many people came to the shop in person",
        "நேரில் வந்தவர்கள் எத்தனை", "வாக்கினி எத்தனை"]),
    ("admin", "how many followers", "evlo followers", [
        "how many followers", "evlo per follow panranga", "followers count", "எத்தனை பேர் பின்தொடர்கிறார்கள்"]),
    ("admin", "how many profile visits", "evlo profile visits", [
        "profile visits", "evlo per en profile paathaanga", "how many people viewed my profile", "profile views"]),
    ("admin", "how many direction requests", "evlo direction requests", [
        "direction requests", "evlo per vazhi kettaanga", "how many people asked for directions", "map directions count"]),
    ("admin", "how many shares", "evlo shares", [
        "how many shares", "evlo per share pannanga", "share count", "how many times was my shop shared"]),
    ("secretary", "how many dishes in menu", "menu la evlo dishes", [
        "how many dishes", "menu la evlo items", "total items in menu", "எத்தனை உணவு மெனுவில்",
        "evlo dish vechirukom", "how many things are on my menu",
        "how many items do I sell", "evlo items vikkirom"]),
    ("secretary", "show menu", "menu kaattu", [
        "show menu", "menu kaattu", "en menu list", "மெனு காட்டு", "what do we serve"]),
    ("secretary", "show active offers", "ippo enna offers", [
        "active offers", "ippo enna offer", "running offers", "current discounts", "இப்போ என்ன ஆஃபர்",
        "what deals are on now"]),
    ("secretary", "shop timing", "kadai timing enna", [
        "shop timing", "working hours", "kadai eppo open", "kadai eppo moodum", "what time do we open",
        "கடை எப்போ திறக்கும்", "opening hours", "closing time"]),
    ("secretary", "shop address", "kadai address enna", [
        "shop address", "kadai enga irukku", "my location", "where is my shop", "கடை முகவரி", "கடை எங்க இருக்கு"]),
    ("secretary", "how many categories", "evlo categories", [
        "how many categories", "menu categories", "evlo vagai irukku", "என்ன வகைகள்"]),
    ("secretary", "show my posts", "en posts kaattu", [
        "my posts", "evlo post pottiruken", "posters and videos", "என் போஸ்ட்"]),
    ("secretary", "what is my shop name", "en kadai per enna", [
        "shop name", "en kadai per enna", "what is my business called", "கடை பெயர் என்ன", "store name"]),
]


@dataclass
class Match:
    role: str
    question_en: str
    question_tg: str
    score: float


def _text(t: str) -> str:
    t = (t or "").lower()
    if _romanize and re.search(r"[\u0B80-\u0BFF]", t):
        try:
            t = t + " " + _romanize(t).lower()        # keep the Tamil too: the patterns know both
        except Exception:
            pass
    return t


def concepts(text: str) -> set[str]:
    t = _text(text)
    found = {c for c, rx in _CONCEPTS if rx.search(t)}
    if "present" in found and _MONEY_CAME.search(t):
        found.discard("present")                         # "evlo rooba vandhuchu": money came in, not staff
    return found


_MONEY_CAME = re.compile(r"\b(?:kaasu|rooba\w*|rupa\w*|panam|money|cash)\s+vandh\w*|காசு\s*வந்\S*|பணம்\s*வந்\S*", re.I)


def _features(text: str) -> Counter:
    t = _text(text)
    f: Counter = Counter()
    for c in concepts(text):
        f["#" + c] += 6                                  # meaning counts most
    for w in re.findall(r"[a-z]+|[\u0B80-\u0BFF]+", t):
        w = f" {w} "
        for i in range(len(w) - 2):
            f[w[i:i + 3]] += 1
    return f


class _Index:
    def __init__(self):
        self.items: list[tuple[int, Counter]] = []
        df: Counter = Counter()
        for k, (_, q, tg, ex) in enumerate(BANK):
            for e in [q, tg] + ex:
                feats = _features(e)
                self.items.append((k, feats))
                df.update(feats.keys())
        n = len(self.items)
        self.idf = {f: math.log((1 + n) / (1 + d)) + 1 for f, d in df.items()}
        self.vecs = [(k, self._weigh(f)) for k, f in self.items]

    def _weigh(self, f: Counter) -> dict:
        v = {k: c * self.idf.get(k, math.log(1 + len(self.items)) + 1) for k, c in f.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {k: x / norm for k, x in v.items()}

    def best(self, text: str) -> tuple[int, float]:
        q = self._weigh(_features(text))
        scores: dict[int, float] = {}
        for k, v in self.vecs:
            s = sum(w * v.get(f, 0.0) for f, w in q.items())
            if s > scores.get(k, 0.0):
                scores[k] = s
        if not scores:
            return -1, 0.0
        k = max(scores, key=scores.get)
        return k, scores[k]


_INDEX: _Index | None = None

# asking the shop to DO something (the editors and flows handle those): never answer a read question for it
_DO = re.compile(r"\b(?:wish|anupp\w*|send|call\s+pannu|delete|remove|add|serr?\w*\s+pannu|update|change|maathu|"
                 r"mark\s+pannu|podu|post\s+pannu|create|make\s+(?:a|an|the|my|poster|video|offer)\b|hire\s+pannu|fire|block|edit)\b|"
                 r"அனுப்பு\S*|நீக்கு\S*|சேர்\S*|மாற்று\S*|போடு", re.I)

# meaning words a known question NEEDS: never answer "staff count" for a question with no staff word in it
_NEEDS = {
    "how many staff do I have": ({"staff"}, {"count"}), "show staff list": ({"staff"}, {"who"}),
    "who is present today": {"present"}, "who is absent today": {"absent"}, "who is on leave today": {"leave"},
    "how many job posts": {"job"}, "applicants list": {"applicant"}, "how many applicants are shortlisted": {"shortlist"},
    "who resigned": {"resign"}, "show interview list": {"interview"},
    "top selling dish": {"most"}, "least selling dish": {"least"}, "average rating": {"rating"},
    "show bad reviews": {"bad"}, "compare this month and last month": {"compare"},
    "pending payments": {"pending"}, "unpaid salary": {"salary", "pending"}, "salary of each staff": {"salary"},
    "salary paid this month": {"salary"}, "cash vs upi": {"paymode"}, "subscription payment history": {"plan"},
    "is my shop verified": {"verified"}, "what is my plan": {"plan"}, "when does my plan expire": {"plan"},
    "how many walk-ins": {"walkin"}, "how many followers": {"follow"}, "how many profile visits": {"visit"},
    "how many direction requests": {"direction"}, "how many shares": {"share"},
    "how many dishes in menu": {"dish"}, "show menu": {"menu"}, "show active offers": {"offer"},
    "shop timing": {"timing"}, "shop address": {"address"}, "how many categories": {"category"},
    "show my posts": {"post"}, "what is my shop name": {"name"},
    "what are my sales today": {"sales"}, "sales this month": {"sales"}, "sales this week": {"sales"},
    "sales yesterday": {"sales"}, "how many bills today": {"bills"}, "how many reviews": {"review"},
}


def match(text: str) -> Match | None:
    """The known question this one means, or None. score: SURE and above = answer it, MAYBE..SURE = ask first."""
    global _INDEX
    if not text or len(text.strip()) < 4 or _DO.search(_text(text)):
        return None                                      # "staff ku birthday wish pannu": a request, not a question
    if _INDEX is None:
        _INDEX = _Index()
    k, score = _INDEX.best(text)
    if k < 0 or score < MAYBE:
        return None
    role, q, tg, _ = BANK[k]
    have = concepts(text)
    need = _NEEDS.get(q, set())
    groups = need if isinstance(need, tuple) else (need,)
    if any(g and not (g & have) for g in groups):
        return None                                      # a meaning word that question needs is missing: not it
    return Match(C.ROLE_ALIASES.get(role, role), q, tg, round(score, 3))     # "sales" is the Marketing Manager now


# meaning words that belong to one agent only: a hand-over to that agent is never overridden when one is present
ROLE_CONCEPTS = {
    "hr": {"staff", "present", "absent", "leave", "job", "applicant", "shortlist", "resign", "interview"},
    "sales": {"sales", "bills", "most", "least", "rating", "review", "bad", "compare"},
    "accounting": {"pending", "salary", "paymode"},
    "admin": {"verified", "plan", "walkin", "follow", "share", "visit", "direction"},
    "secretary": {"menu", "offer", "timing", "address", "price", "category", "post"},
}
ROLE_CONCEPTS["marketing"] = ROLE_CONCEPTS["sales"] | {"post", "offer"}
ROLE_CONCEPTS["accounting"] = ROLE_CONCEPTS["accounting"] | {"order", "walkin"}   # bills / orders / walk-ins: Accounts
ROLE_CONCEPTS["admin"] = ROLE_CONCEPTS["admin"] - {"walkin"}          # c5e4970: the Sales Manager became the Marketing Manager


# --- the model as a CHOOSER (rules and the matcher both missed) --------------------------------------------------
# The model never writes an answer or SQL here: it only picks one known question or action from a numbered list, and
# a dish from the vendor's own menu, as JSON. Everything it returns is checked; anything else -> None.
ACTIONS = {"offer_poster": "make an offer poster for a dish", "offer_video": "make an offer video for a dish"}


def _choices() -> list[tuple[str, str, str]]:
    """(id, role, text): every known question, then the actions."""
    # actions only: on questions the small model answered "none" for nearly all Tanglish (the matcher does those)
    return [(a, "secretary", d) for a, d in ACTIONS.items()] + [("none", "", "anything else")]


# a word that hints at a poster / video / offer: only then is the model asked to choose
ACTION_CUE = re.compile(r"\b(?:offers?|promo\w*|ads?|advert\w*|vilambar\w*|posters?|videos?|reels?|banners?|"
                        r"discounts?|off|deal|combo)\b|\d+\s*%|விளம்பர\S*|ஆஃபர்|போஸ்டர்|வீடியோ", re.I)


def _slug(q: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")


def extract(text: str, menu: list[str], chat_fn, model: str | None = None) -> dict | None:
    """-> {"role", "question" | "action", "dish", "percent"} or None. chat_fn(messages, temperature, fmt, model)."""
    import json
    choices = _choices()
    listing = "\n".join(f"{cid}: {t}" for cid, _, t in choices)
    dishes = ", ".join(menu[:80])
    system = ("You read a food-shop owner's message (Tamil, Tanglish or English, often mis-heard by a microphone) and "
              "pick what they want from the list. Reply ONLY with JSON: "
              '{"choice": "<id from the list or none>", "dish": "<dish exactly as written in the menu, or null>", '
              '"percent": <number or null>}. If nothing in the list fits, choice is "none". Never invent a dish.\n'
              f"List:\n{listing}\nMenu: {dishes}")
    try:
        raw = chat_fn([{"role": "system", "content": system}, {"role": "user", "content": text}], 0.0, "json", model)
        data = json.loads(raw or "{}")
    except Exception:
        return None
    cid = str(data.get("choice") or "none").strip()
    hit = next(((r, t) for c, r, t in choices if c == cid and c != "none"), None)
    if not hit:
        return None
    dish = data.get("dish")
    dish = next((m for m in menu if dish and m.lower() == str(dish).lower().strip()), None)
    try:
        pct = float(data.get("percent")) if data.get("percent") not in (None, "", "null") else None
    except (TypeError, ValueError):
        pct = None
    if pct is not None and not (0 < pct <= 70):
        pct = None
    role, t = hit
    if cid in ACTIONS:
        if not dish:
            return None                                   # an action needs a real dish from the menu
        return {"role": C.ROLE_ALIASES.get(role, role), "action": cid, "dish": dish, "percent": pct}
    q = t
    # the model's pick must still share a meaning word with the message (no free guesses)
    need = _NEEDS.get(q, set())
    groups = need if isinstance(need, tuple) else (need,)
    have = concepts(text)
    if not have or (groups and not any(g & have for g in groups if g)):
        return None
    return {"role": C.ROLE_ALIASES.get(role, role), "question": q, "dish": None, "percent": None}
