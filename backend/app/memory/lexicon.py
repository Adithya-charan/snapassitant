"""Deterministic multilingual (EN/HI/TE + romanised) phrase tables. Code, not the LLM, decides on these."""
import re

def _rx(*pats: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in pats), re.I)

FAILED = _rx(
    r"\balready (tried|did|done)", r"\b(i )?(did|tried) (that|it|this)\b", r"\b(did|tried) (it |that )?(yesterday|twice|before|already|many times|multiple times)",
    r"didn'?t work", r"did not work", r"doesn'?t work", r"does not work", r"not working", r"\bsame (problem|issue|error|thing)\b",
    r"nothing (has )?changed", r"no change", r"\bstill (not|no|the same|can'?t|cannot|doesn'?t|isn'?t|same|showing|failing|nothing)\b",
    r"(solution|that|it|this) (did not|didn'?t|does not|doesn'?t) help", r"no luck", r"that failed", r"failed again", r"no improvement", r"\bnot helping\b",
    r"काम नहीं", r"नहीं हुआ", r"पहले ही", r"फिर भी", r"वही (समस्या|प्रॉब्लम)", r"कोई फर्क नहीं",
    r"kaam nahi", r"nahi hua", r"pehle hi", r"phir bhi", r"wahi (problem|issue)", r"kuch nahi badla",
    r"పని చేయలేదు", r"ఇప్పటికే", r"అదే సమస్య", r"ఏమీ మారలేదు", r"work avvaledu", r"pani cheyyaledu", r"ippatike", r"same problem ga",
)
SUCCESS = _rx(
    r"\b(it |that )?(worked|fixed|solved|resolved)\b", r"working (now|fine|again)", r"(works|work) now", r"problem (is )?(solved|gone|fixed)",
    r"got it working", r"i can (see|access|open|log ?in) (it |the course |my course )?now",
    r"ठीक हो गया", r"हो गया", r"काम कर रहा", r"theek ho gaya", r"ho gaya", r"kaam kar raha",
    r"పని చేస్తోంది", r"అయ్యింది", r"ayindi", r"pani chestunnadi",
)
HUMAN = _rx(
    r"\b(talk|speak|chat) (to|with) (a |an |the )?(human|person|agent|someone|real|representative|support|executive)",
    r"connect me (to|with) (a |an |the )?(support|human|agent|person|someone|executive|representative)",
    r"(need|want|get me|give me) (a |an )?(real|live|human) (person|human|agent|being)", r"\breal person\b", r"\bhuman (agent|support|being)?\b(?=.*(talk|speak|want|need|connect)|$)",
    r"(please )?call me\b", r"call (me )?back", r"don'?t want to (talk|speak) (to|with) (a )?(bot|robot|ai)", r"\bnot (a )?(bot|robot)\b.*(person|human|agent)", r"(customer )?(care|support) (agent|executive)",
    r"\bagent please\b", r"\bescalate\b", r"speak with an agent", r"i want (to talk|support)",
    r"इंसान से", r"एजेंट से (बात|बात करनी)", r"insaan se baat", r"(agent|human|insan) se baat", r"mujhe call karo", r"मुझे कॉल करो",
    r"మనిషితో", r"ఏజెంట్\S* మాట్లాడ", r"agent (tho|to) matlad", r"manishi tho",
)
SENSITIVE = _rx(
    r"(want|need|give|get|process|request|issue|demand).{0,25}(refund|money back)", r"refund (my|me|now|please)", r"chargeback",
    r"\blegal\b", r"lawyer", r"consumer court", r"\bfraud\b", r"\bscam\b", r"\bhack(ed)?\b", r"unauthori[sz]ed", r"delete my (account|data)", r"harass",
)
_FRUS_CI = _rx(
    r"frustrat", r"ridiculous", r"waste of", r"useless", r"\bworst\b", r"\bangry\b", r"fed up", r"annoy", r"again and again", r"so many times",
    r"terrible", r"pathetic", r"!!+",
)
_CAPS = re.compile(r"\b[A-Z]{4,}\b.*\b[A-Z]{4,}\b")


def is_frustrated(text: str) -> bool:
    return bool(_FRUS_CI.search(text) or _CAPS.search(text))
