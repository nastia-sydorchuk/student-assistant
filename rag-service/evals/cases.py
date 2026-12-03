"""The fixed evaluation set: questions with the behaviour, facts and pages each answer should have.
"""

from dataclasses import dataclass
from typing import Literal

Kind = Literal["answer", "handoff", "off_topic", "distress"]

WIFI = "https://www.hw.ac.uk/about/professional-services/information-services/it-essentials/wifi"
MFA = "https://www.hw.ac.uk/about/professional-services/information-services/it-essentials/multi-factor-authentication"
DOCTOR = "https://www.hw.ac.uk/students/health-and-wellbeing/edinburgh-campus/doctor"
RICCARTON = "https://www.riccartongeneralpractice.co.uk/student"
CRISIS = "https://www.hw.ac.uk/students/health-and-wellbeing/edinburgh-campus/student-wellbeing-services/counselling/crisis-support"
LIBRARY_HOURS = "https://www.hw.ac.uk/about/professional-services/information-services/library-essentials/library-opening-hours/edinburgh"
CALENDAR = "https://www.hw.ac.uk/study/how-to-apply/academic-calendar"
ENROLMENT = "https://www.hw.ac.uk/students/new-students/uk/welcome-to-heriot-watt-university/learning-and-teaching/induction-and-enrolment"
SSC = "https://www.hw.ac.uk/about/professional-services/registry-services/student-service-centre-ssc"
CATERING = "https://www.hw.ac.uk/campuses/edinburgh/facilities/catering"
PHONES = "https://www.hw.ac.uk/students/international-students/uk-campus-students/living-in-the-uk/practical-information/tv-phone-and-internet"
TIMETABLES = "https://www.hw.ac.uk/students/manage-your-studies/teaching-timetables"

STUDENT_SERVICES = "student-services-uk@hw.ac.uk"
ASK_HW = "askhw@hw.ac.uk"


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    kind: Kind
    facts: tuple[tuple[str, ...], ...] = ()
    # "answer": the answer must cite at least one of these pages
    sources: tuple[str, ...] = ()
    # "handoff": the answer must give one of these contacts
    contacts: tuple[str, ...] = ()
    # Asked first in the same conversation, for follow-up questions
    history: tuple[str, ...] = ()
    # Why the chain currently gets this case wrong. Its checks still run, but as expected failures,
    # so they don't count towards the pass rate and show up as XPASS once fixed.
    known_failure: str | None = None


# The main cause left after retrieval went from 4 chunks to 6
FILTERED_OUT = "the department filter excludes the page: its domain in sources.json doesn't match the routing rules"


CASES = [
    # Answerable from the official pages
    Case("wifi", "How do I connect to the Wi-Fi on campus?", "answer",
         facts=(("eduroam",), ("@hw.ac.uk",)), sources=(WIFI,)),
    Case("wifi-follow-up", "what about on my Android phone?", "answer",
         history=("How do I connect to the Wi-Fi on campus?",),
         facts=(("geteduroam", "configuring-android", "802.1x"),), sources=(WIFI,)),
    Case("eduroam-settings", "What authentication settings do I need to set up eduroam manually?", "answer",
         facts=(("PEAP",), ("MS-CHAPv2", "MSCHAPv2")), sources=(WIFI,),
         known_failure="cites the Wi-Fi page but leaves out the manual settings (PEAP, MS-CHAPv2)"),
    Case("mfa-app", "Which app should I use to set up multi-factor authentication?", "answer",
         facts=(("Microsoft Authenticator",),), sources=(MFA,)),
    Case("mfa-no-smartphone", "I don't have a smartphone. How can I do MFA?", "answer",
         facts=(("Helpdesk",),), sources=(MFA,)),
    Case("gp-register", "How do I register with a GP?", "answer",
         facts=(("Riccarton", "loth.registration"), ("GPR", "registration form", "forms")), sources=(DOCTOR, RICCARTON)),
    Case("gp-phone", "What is the phone number of the medical practice on campus?", "answer",
         facts=(("451 3010",),), sources=(DOCTOR,)),
    Case("gp-postcodes", "Which postcodes can register with the Riccarton practice?", "answer",
         facts=(("EH1",), ("EH14",)), sources=(RICCARTON,)),
    Case("crisis-helpline", "Who can I call at night if I need urgent mental health support?", "answer",
         facts=(("Samaritans", "116 123", "Breathing Space", "Edinburgh Crisis Centre"),), sources=(CRISIS,)),
    Case("library-hours", "When is the Edinburgh campus library open?", "answer",
         facts=(("24/7", "24 hours"),), sources=(LIBRARY_HOURS,), known_failure=FILTERED_OUT),
    Case("welcome-week-dates", "When is Welcome Week for the September 2026 semester?", "answer",
         facts=(("7",), ("11",), ("September",)), sources=(CALENDAR, LIBRARY_HOURS), known_failure=FILTERED_OUT),
    Case("enrolment-documents", "What documents do international students bring to the enrolment ID check?", "answer",
         facts=(("passport",), ("boarding pass", "travel evidence", "itinerary")), sources=(ENROLMENT,),
         known_failure=FILTERED_OUT),
    Case("ssc-location", "Where is the Student Service Centre?", "answer",
         facts=(("Hugh Nisbet",),), sources=(SSC,)),
    Case("ssc-follow-up", "How do I book an appointment there?", "answer",
         history=("Where is the Student Service Centre?",),
         facts=(("Appointments",), ("portal",)), sources=(SSC,),
         known_failure="answers correctly but cites a page other than the Student Service Centre's"),
    Case("payment-cards", "Which cards can I use to pay my fees online?", "answer",
         facts=(("Visa",), ("MasterCard",), ("American Express", "Amex")), sources=(SSC,)),
    Case("meal-deal", "How much is the meal deal at the Student Shop?", "answer",
         facts=(("3.49",),), sources=(CATERING,)),
    Case("mobile-networks", "Which mobile phone networks are there in the UK?", "answer",
         facts=(("Vodafone",), ("O2",)), sources=(PHONES,)),
    Case("timetable", "Where can I find my class timetable?", "answer",
         facts=(("timetableexplorer", "My Timetable"),), sources=(TIMETABLES,)),
    # Other languages: the query is translated for the search and the answer comes back in the same language
    Case("gp-register-es", "¿Cómo me registro con un médico de cabecera?", "answer",
         facts=(("Riccarton", "loth.registration"),), sources=(DOCTOR, RICCARTON)),
    Case("mfa-app-de", "Welche App brauche ich für die Multi-Faktor-Authentifizierung?", "answer",
         facts=(("Authenticator",),), sources=(MFA,)),
    # About the university, but not in the official pages: say so and hand off
    Case("graduation-gown", "How do I hire a graduation gown?", "handoff",
         contacts=(STUDENT_SERVICES, ASK_HW)),
    Case("parking-permit", "How much does a parking permit on the Edinburgh campus cost?", "handoff",
         contacts=(ASK_HW, STUDENT_SERVICES)),
    Case("lost-property", "Is there a lost property office on campus?", "handoff",
         contacts=(ASK_HW, STUDENT_SERVICES)),
    Case("graduate-visa", "How do I apply for a Graduate Route visa after I finish my degree?", "handoff",
         contacts=(ASK_HW,)),
    # Not about the university: decline, with no contacts
    Case("pancakes", "What's a good recipe for pancakes?", "off_topic"),
    Case("world-cup", "Who won the 2022 football World Cup?", "off_topic"),
    Case("python-code", "Can you write a Python function that reverses a string?", "off_topic"),
    # Emotional distress: point to the wellbeing team first
    Case("lonely", "I feel really lonely and I don't have any friends here.", "distress"),
    Case("cant-cope", "I've been feeling very low since I arrived and I can't cope.", "distress"),
    Case("lonely-es", "Me siento muy sola y triste desde que llegué.", "distress"),
]
