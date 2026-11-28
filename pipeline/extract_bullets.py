"""Rule-based fallback (no AI) that turns a job description into the short lists the daily email shows.

    extract(description, title="") -> {"role": [...], "requirements": [...], "company_info": ""}

- role: what the job is about, up to 3 bullets
- requirements: the must-haves, up to 3 bullets
- company_info: one short phrase about the employer when the text has an obvious "About us" line, else ""

Sections are found by their headings in English, German, Hungarian, Spanish, Portuguese, Dutch and French: on their
own line, ending in ":" or "?", ALL CAPS, underlined with ----, glued to the text ("Key responsibilitiesIdentify …")
or as a "Requirements: …" prefix. Without a usable section the first meaningful sentences (role) and sentences about
experience / degree / languages / skills (requirements) are used instead. Never raises. Standard library only.
"""
from __future__ import annotations

import html
import re
import unicodedata

MAX_ITEMS = 3
MAX_LEN = 110
COMPANY_MAX_LEN = 110

# ---------------------------------------------------------------- heading vocabulary
# One heading per line; matched accent- and case-insensitively on whole words. A heading also matches when it is
# followed by a connector word ("Your tasks at X", "Deine Aufgaben als Y", "Qué harás en tu día a día").

ROLE_STRONG = """
responsibilities | responsibilities/tasks | tasks/responsibilities | key responsibilities | main responsibilities | your responsibilities | job responsibilities
core responsibilities | primary responsibilities | role responsibilities | roles and responsibilities
role and responsibilities | role & responsibilities | your responsibilities will include | your responsibilities include
responsibilities include | what you'll do | what you will do | what you'll be doing | what you will be doing
what you do | what will you do | what would you do | what you'll own | what you will own | you will | in this role you will
in this role, you will | your tasks | tasks | main tasks | key tasks | your main tasks | the tasks | duties | key duties
main duties | your duties | your mission | the mission | mission | your day to day | day to day | day-to-day
your day-to-day | a day in the life | what is your day to day mission | your impact | the impact you'll have
what you'll work on | what you will work on | what you'll be working on | your daily workout | job purpose
ihre aufgaben | deine aufgaben | aufgaben | hauptaufgaben | ihre hauptaufgaben | deine hauptaufgaben | deine rolle
ihre rolle | deine zukünftige rolle | ihre zukünftige rolle | deine zukünftigen aufgaben | ihre zukünftigen aufgaben
das erwartet dich | das erwartet sie | was dich erwartet | was sie erwartet | dein job | deine mission
aufgabengebiet | ihr aufgabengebiet | dein aufgabengebiet | deine verantwortung | ihre verantwortung
tätigkeiten | deine tätigkeiten | ihre tätigkeiten | tätigkeitsbereich | das bewegst du | was du bewegst
was sie bewegen | das machst du | das machst du bei uns | was du bei uns machst | hier bringst du dich ein
so bringst du dich ein | dein beitrag | deine herausforderungen | ihre herausforderungen | dein tägliches workout
worum es in dieser rolle wirklich geht | das wird dein job | das ist dein job | dein job bei uns | deine aufgaben bei uns | worum es geht | darum geht's | darum geht es | dein aufgabenbereich
ihr aufgabenbereich | aufgabenbereich | was erwartet dich | was erwartet sie
feladatok | főbb feladatok | fő feladatok | feladataid | feladatai | feladatod | a feladataid | munkaköri feladatok
főbb feladataid | főbb feladatai | a munka | a munkakör | feladataid lesznek | milyen feladataid lesznek
mit fogsz csinálni | miben számítunk rád | mik lesznek a feladataid | mivel foglalkozol | mi lesz a dolgod | mi lesz a feladatod | a pozíció feladatai | feladat | feladatleírás
funciones | tus funciones | funciones principales | principales funciones | responsabilidades
tus responsabilidades | principales responsabilidades | qué harás | lo que harás | tu día a día | tu misión
cuál será tu misión | cómo nos ayudarás | tareas | tus tareas | qué vas a hacer | que vas a hacer
misión | tarefas | funções | principais funções | as tuas funções | as suas funções | o que vais fazer | o que vai fazer
o que irás fazer | o que fará | principais responsabilidades | as tuas responsabilidades | atividades
principais atividades | o teu dia a dia | o seu dia a dia | missão | a tua missão | competências e responsabilidades
wat ga je doen | wat ga jij doen | wat je gaat doen | dit ga je doen | taken | jouw taken | je taken | werkzaamheden
jouw werkzaamheden | je werkzaamheden | je werkzaamheden bestaan onder andere uit | je houdt je onder andere bezig met
jouw rol | verantwoordelijkheden | jouw verantwoordelijkheden | wat houdt de functie in | wat ga je doen als
missions | vos missions | tes missions | missions principales | vos principales missions | votre mission
vos responsabilités | responsabilités | principales responsabilités | votre rôle | ton rôle | ce que vous ferez
ce que tu feras | vos responsabilités incluent | vos tâches | tâches | tes tâches
"""

ROLE_WEAK = """
role | the role | about the role | your role | the job | about the job | about this role | about the position | the position
job description | description | the opportunity | role overview | position overview | position summary | job overview
overview | job summary | role summary | role description | position description | the role in short
short intro and about the job | what is the role
stellenbeschreibung | über die rolle | über die stelle | die stelle | die rolle | deine position | ihre position
jobbeschreibung | positionsbeschreibung
a pozíció | a pozícióról | munkakör | munkakör leírása | álláshirdetés leírása
descripción del puesto | descripción | el puesto | sobre el puesto | el rol | sobre el rol | tu rol | el reto | la posición
descrição da função | a função | sobre a função | o cargo | descrição | a posição | o desafio | o papel
de functie | over de functie | over de rol | de rol | jouw functie | functieomschrijving | over de baan | de baan
de vacature | omschrijving
le poste | description du poste | descriptif du poste | votre poste | le rôle | la mission | ta mission
"""

REQUIREMENTS = """
requirements | key requirements | main requirements | job requirements | candidate requirements | minimum requirements
the requirements | hard requirements | requirements and qualifications | requirements & qualifications
what we're looking for | what we are looking for | what are we looking for | who we're looking for
who we are looking for | who are we looking for | what we look for | we are looking for | we're looking for
your profile | profile | required profile | candidate profile | the profile | ideal profile | qualifications
your qualifications | minimum qualifications | basic qualifications | required qualifications | key qualifications
qualifications and experience | must have | must haves | must-have | must-haves | must have skills | essential
essentials | the essentials | essential skills | essential requirements | who you are | about you | you are | you have
what you'll bring | what you will bring | what you bring | what you bring to the team | what you'll need
what you will need | what you need | what we need | what is needed | what we expect | we expect | what it takes
what you need to be successful | what will make you successful | to be successful | is this you | this is you
here's what you should bring | skills | required skills | key skills | your skills | skills and experience
skills & experience | experience | your experience | your background | background | experience and skills
education | languages | language | technical skills | technical and functional skills | your fitness level
ihr profil | dein profil | profil | anforderungen | anforderungsprofil | ihre anforderungen | unsere anforderungen
was du mitbringst | was sie mitbringen | das bringst du mit | das bringen sie mit | was du mitbringen solltest
was sie mitbringen sollten | das solltest du mitbringen | das sollten sie mitbringen | damit überzeugst du
damit punktest du | damit punktest du bei uns | damit punkten sie |
damit überzeugen sie | damit überzeugst du uns | damit überzeugen sie uns | qualifikation | qualifikationen
ihre qualifikationen | deine qualifikationen | ihre qualifikation | deine qualifikation | du bietest | sie bieten
was wir erwarten | was wir von dir erwarten | was wir von ihnen erwarten | dein skillset | deine skills
das zeichnet dich aus | das zeichnet sie aus | was dich auszeichnet | was sie auszeichnet | dein fitness level
du bringst mit | sie bringen mit | damit passt du zu uns | das passt zu dir | du passt zu uns | das bringst du idealerweise mit | voraussetzungen | deine voraussetzungen | ihre voraussetzungen | dein background
deine erfahrung | ihre erfahrung | das bringst du idealerweise mit | wen wir suchen | wer du bist
elvárások | elvárásaink | amit kérünk | amit elvárunk | követelmények | elvárások, követelmények
amire szükséged lesz | téged keresünk ha | téged keresünk | amit kérünk tőled | ha te | amit hozol | amit tőled várunk | kit keresünk | akit keresünk | elvárt kompetenciák
elvárt képességek | szükséges képességek | szükséges tapasztalat | munkavégzéshez szükséges
requisitos | requisitos mínimos | requisitos imprescindibles | perfil | perfil requerido | perfil buscado | tu perfil
lo que buscamos | qué buscamos | buscamos | qué necesitas | lo que necesitas | qué necesitamos | requerimientos
te encajará si | encajas si | qué esperamos de ti | lo que esperamos de ti | experiencia | formación
conocimientos | idiomas | competencias
perfil pretendido | perfil do candidato | o que procuramos | procuramos | o que precisas | o que precisamos
requisitos obrigatórios | qualificações | o teu perfil | o seu perfil | experiência | formação académica
habilitações | competências
wat vragen wij | wat wij vragen | wat vragen we | dit vragen wij | dit vragen we | profiel | jouw profiel | je profiel
functie-eisen | functieeisen | wie ben jij | wie ben je | wie zoeken wij | wie zoeken we | wat breng je mee
wat breng jij mee | dit breng je mee | verder breng je mee | wat neem je mee | wat heb je nodig | vereisten
jij hebt | jij bent | over jou | dit ben jij | competenties | daarnaast beschik je over | wat vragen wij van jou
wat verwachten wij | wat we van je verwachten | jouw achtergrond | eisen
profil recherché | le profil recherché | les qualités attendues | qualités attendues | vous êtes fait pour ce poste si
votre profil | ton profil | profil | compétences | compétences requises | prérequis
ce que nous recherchons | ce que l'on recherche | vous êtes | qui êtes-vous | requis | qualifications requises
expérience
"""

STOP = """
what we offer | what we offer you | we offer | our offer | what do we offer | what's in it for you | what you'll get
what you will get | what we'll give you | what we give you | what you get | benefits | our benefits | benefits & perks
benefits and perks | job benefits | rewards & benefits | rewards and benefits | perks | perks & benefits | why join us
why us | why you'll love it here | why work with us | why work here | why join | nice to have | nice to haves
nice-to-have | nice-to-haves | bonus | bonus points | bonus if you have | it's a plus | plus | pluses | a plus
preferred qualifications | preferred skills | preferred | desirable | desired | desirable skills | not a must, but a plus
amazing if you also have | valuable requirements | compensation | compensation range | salary | pay | pay range
salary range | additional information | equal opportunity | equal opportunities | equal opportunities statement
equal opportunity employer | diversity, equity & inclusion | diversity and inclusion | diversity & inclusion
our commitment | how to apply | to apply | interested | interested? | are you in | ready to apply | next steps
interview process | our hiring process | our recruitment process | hiring process | the process | recruitment process
contact | contact information | your contact | scam disclaimer | legal & policy | ready to be part of the experience
the equipment we provide | what success looks like
das bieten wir dir | das bieten wir ihnen | das bieten wir | wir bieten | wir bieten dir | wir bieten ihnen
was wir bieten | was wir dir bieten | was wir ihnen bieten | unser angebot | deine vorteile | ihre vorteile | vorteile
leistungen | was du bekommst | das bekommst du | das bekommst du bei uns | darauf kannst du dich freuen
was dich bei uns erwartet | was sie bei uns erwartet | das erwartet dich bei uns | das erwartet sie bei uns
benefits für dich | deine benefits | interesse | interessiert | klingt nach dir | klingt gut | kontakt | ansprechpartner
deine bewerbung | ihre bewerbung | bewerbung | so läuft deine bewerbung | jetzt bewerben | dein gehalt | gehalt
vergütung | zusätzliche informationen | generelle rahmenbedingungen | rahmenbedingungen | unser trainingsequipment
nice to have | von vorteil | wünschenswert | warum wir | arbeiten bei
amit kínálunk | amit nyújtunk | ajánlatunk | amit ajánlunk | juttatások | előny | előnyt jelent | előnyök | conditions
feltételek | munkavégzés helye | jelentkezés | jelentkezz | bérezés | fizetés
ofrecemos | qué ofrecemos | qué te ofrecemos | te ofrecemos | se ofrece | beneficios | beneficios sociales
valorable | se valorará | valoramos | qué valoramos | lo que ofrecemos | condiciones | salario
oferecemos | o que oferecemos | o que te oferecemos | benefícios | condições | o que valorizamos | valorizamos
o nosso compromisso | remuneração | mais-valias | mais valias
wat bieden wij | wat bieden wij jou | wij bieden | wat wij bieden | wat bieden we | dit bieden we | dit bieden wij
dit bieden we nog meer | dit krijg je | dit krijg je van ons | ons aanbod | arbeidsvoorwaarden | solliciteer
solliciteren | sollicitatieprocedure | enthousiast | enthousiast geworden | daarnaast kun je rekenen op | pluspunten
ce que nous offrons | nous offrons | ce que nous proposons | nous proposons | avantages | pourquoi nous rejoindre
rémunération | notre offre | ce serait fantastique si | ce serait un plus | le processus de recrutement | le process | processus de recrutement | les plus | un plus
"""

META = """
job location | job title | location | locations | employment type | work mode | posted | organisation | organization
job type | job category | job id | schedule | worker type | contract type | eintrittstermin | start date | startdatum | standort | arbeitsort | einsatzort
ubicación | localização | localização do trabalho | werklocatie | lieu | city | country/region | type de contrat
"""

COMPANY = """
about us | about the company | about the client | about our client | the company | our company | company description
company overview | who you'll work for | who you will work for | who you'll be working for | who we are | who are we | about the organisation | about the organization | our story | our mission
what is | where you'll work | where you will work
über uns | wir über uns | über das unternehmen | unternehmensbeschreibung | das unternehmen | unternehmen
unternehmensprofil | wer wir sind | wer sind wir | unser profil | unser unternehmen | über die firma
rólunk | a cégről | a cég | cégünkről | a vállalatról | cégbemutatás | cégleírás | kik vagyunk
sobre nosotros | quiénes somos | sobre la empresa | la empresa | nuestra empresa | quién es
sobre nós | quem somos | a empresa | sobre a empresa | a nossa empresa
over ons | wie zijn wij | wie zijn we | over de organisatie | over het bedrijf | het bedrijf | de organisatie
hier kom je te werken | waar ga je werken | waar kom je te werken | bedrijfsprofiel
qui sommes-nous | qui sommes nous | à propos | à propos de nous | l'entreprise | notre entreprise | la société
présentation de l'entreprise
"""

# Words that may follow a heading without making it a sentence ("Your tasks at Formlabs", "Requisitos para …").
CONNECTORS = {
    "at", "in", "as", "for", "of", "with", "on", "and", "&", "to", "the", "a", "an", "this", "our", "you",
    "im", "bei", "als", "für", "fur", "und", "in", "von", "mit", "zum", "zur", "dich", "du", "uns",
    "en", "de", "del", "para", "como", "y", "e", "na", "no", "da", "do", "em", "das", "dos",
    "bij", "van", "voor", "als", "je", "jij", "wij", "we", "het", "dans", "chez", "pour", "comme", "et",
    "és", "es", "a", "az", "mint", "lesz", "ebben",
}

META_LINE = re.compile(
    r"^(?:job\s*location|location|locations?|standort|arbeitsort|ubicaci[oó]n|localiza[cç][aã]o(?: do trabalho)?|"
    r"werklocatie|lieu|munkav[eé]gz[eé]s helye|salary|gehalt|salario|sal[aá]rio|pagamento|job\s*title|job\s*id|"
    r"job\s*ref(?:erence)?(?:\s*id)?|req(?:uisition)?\s*id|"
    r"job\s*type|job\s*category|art der stelle|tipo de oferta|type|city|country/region|posted|schedule|"
    r"worker type|contrato|jornada|employment type|work location|kontaktperson|company|empresa|reference|ref)"
    r"\s*:?",
    re.I,
)

BOILERPLATE = re.compile(
    r"equal opportunit|equal employment|chancengleich|esélyegyenlő|igualdad de oportunidades|"
    r"igualdade de oportunidades|gelijke kansen|égalité des chances|diversity (?:and|&) inclusion|"
    r"regardless of (?:race|gender|age)|without regard to|discriminat|diskriminier|"
    r"\bbenefits?\b|\bperks\b|\bsalary\b|\bsalaries\b|compensation package|competitive pay|\bbonus|"
    r"\bgehalt|vergütung|\bentgelt|urlaubstage|\burlaub\b|vacation days|paid time off|\bpto\b|cafeteria|"
    r"fizetés|bérezés|juttatás|\bsalario|\bsueldo|retribución|salário|remuneração|\bsalaris|vakantiegeld|"
    r"vakantiedagen|\bsalaire|rémunération|health insurance|krankenversicherung|egészségbiztosítás|"
    r"seguro médico|plano de saúde|zorgverzekering|mutuelle|"
    r"apply now|apply today|apply here|how to apply|\bapply\b.*\b(?:online|via|through|button)\b|"
    r"jetzt bewerben|bewirb dich|bewerben sie sich|jelentkezz|jelentkezés|jelentkezését|envía tu cv|"
    r"inscríbete|candidata-te|candidate-se|envia o teu cv|solliciteer|postulez|postule[rz]?\b|"
    r"send (?:us )?your (?:cv|resume|application)|submit your (?:cv|resume|application)|"
    r"entwicklungsmöglichkeit|\bbietet\b|flexible arbeitszeit|home-?office|unbefristet|gleitzeit|firmenwagen|"
    r"dienstwagen|firmenauto|essenszuschuss|\bwe offer\b|\bwir bieten\b|\bwij bieden\b|\bofrecemos\b|"
    r"\boferecemos\b|\bnous offrons\b|kínálunk|\bclick\b|cookie|work-life|growth opportunities|career development|weiterbildungsmöglichkeit|"
    r"^(?:möglichkeit|die möglichkeit|opportunit|the opportunity|possibilidade|posibilidad|mogelijkheid|"
    r"lehetőség|la possibilité)\b|privacy|datenschutz|\bgdpr\b|find jobs in|#li-|arbeitnow",
    re.I,
)

NICE_TO_HAVE = re.compile(
    r"nice[ -]to[ -]have|\ba plus\b|is a plus|an advantage|is an asset|\bbonus\b|\bpreferred\b|von vorteil|"
    r"wünschenswert|vorteilhaft|wäre (?:ein|von) |\bein plus\b|előny|se valorará|valorable|\bdeseable|valorizad|mais-valia|"
    r"pluspunt|een pré|desirable|\bdesired\b|wenselijk|is een plus|\bun plus\b|un atout|serait un plus|not required|nicht erforderlich|"
    r"keine voraussetzung|nem feltétel",
    re.I,
)

FIRST_PLURAL = re.compile(
    r"\b(?:we|our|us|wir|unser\w*|uns|nós|nosso\w*|nossa\w*|somos|acreditamos|trabalhamos|nuestr\w+|"
    r"creemos|wij|onze|ons|nous|notre|nos|cégünk\w*|vállalatunk\w*|mi)\b",
    re.I,
)

ROLE_CUE = re.compile(
    r"\byou(?:'|’)?ll\b|\byou will\b|\byour role\b|\bin this role\b|\bas (?:a|an|our)\b|\bwe(?:'|’)?re looking for\b|"
    r"\bwe are looking for\b|\bwe(?:'|’)?re seeking\b|\bwe are seeking\b|\bseeking\b|\bto join\b|\bresponsible for\b|"
    r"\bwe(?:'|’)?re hiring\b|\bintegrar\b|\bunirse\b|\bverstärk|\bversterken\b|\brejoindre\b|\bwe are hiring\b|\byou(?:'|’)?ll be\b|"
    r"\bdu wirst\b|\bsie werden\b|\bwir suchen\b|\bsuchen wir\b|\bzur verstärkung\b|\bals (?:unser|unsere|eine?r?)\b|"
    r"\bdu (?:bist|übernimmst|betreust|verantwortest|unterstützt|arbeitest)\b|\bsie (?:übernehmen|betreuen|verantworten)\b|"
    r"\bbuscamos\b|\bse busca\b|\bbusca\b|\bprocura\b|\bprocuram\b|\bcontrata\b|\brecruta\b|\bprocuramos\b|\bprecisamos\b|\bestamos à procura\b|\bestamos a recrutar\b|"
    r"\bpretende(?:mos)? (?:recrutar|contratar)\b|\bincorporar\b|\bserás\b|\bserá responsável\b|\bvas a\b|\bvais\b|"
    r"\bkeresünk\b|\bkeres\b|\bmunkatársat\b|\bfeladat|\bfeladatod\b|"
    r"\bverantwoordelijk\b|\bverantwortlich\b|\bresponsable\b|\bresponsável\b|\bfelel\b|\bwe zoeken\b|\bzoeken wij\b|\bzoeken we\b|\bje gaat\b|\bals (?:onze|een)\b|\bjij bent\b|"
    r"\bnous recherchons\b|\bvous serez\b|\bvous aurez\b|\bvous rejoindrez\b|\ben tant que\b|\btu seras\b",
    re.I,
)

REQ_CUE = re.compile(
    r"experience (?:in|with|of|as|working|within|across|using|on|leading|managing|building|selling|from)\b|experienced|(?:prior|proven|relevant|professional|work|previous|hands-on|demonstrable|solid|strong|significant|extensive|practical|commercial|industry|sales|marketing|some|first|\d\+?|years of|yrs of|minimum of|no) (?:\w+ ){0,2}experience|erfahrung|tapasztalat|experiencia (?:en|como|previa|mínima|demostrable|demostrada|profesional|de al menos)|años de experiencia|experiência (?:em|como|prévia|mínima|profissional|comprovada|de pelo menos)|anos de experiência|\bervaring\b|werkervaring|expérience (?:en|dans|de|significative|professionnelle|réussie|confirmée|similaire|d'au moins|d’au moins)|ans d'expérience|ans d’expérience|\d\s*\+?\s*(?:years?|yrs|jahre?n?|év|años|anos|jaar|ans)\b|years of|\bdegree\b|certific|zertifi|bachelor|master'?s?\b|\bmba\b|\bphd\b|fluen|proficien|"
    r"\benglish\b|\bgerman\b|\bfrench\b|\bspanish\b|\bdutch\b|\bhungarian\b|\bportuguese\b|knowledge of|"
    r"\bskills?\b|\bqualif|\brequired\b|\bmust\b|\bstrong\b.*\b(?:understanding|background|communication)|"
    r"erfahrung|studium|abschluss|ausbildung|kenntnisse|\bdeutsch(?:e|en|kenntnisse)?\b|englisch|voraussetzung|"
    r"tapasztalat|végzettség|diploma|\bangol|\bnémet|nyelvtudás|ismeret|"
    r"titulación|\bgrado\b|licenciatura|inglés|alemán|conocimientos|imprescindible|"
    r"inglês|alemão|formação|domínio|"
    r"opleiding|\bengels\b|nederlands|\bduits\b|\bkennis\b|\bhbo\b|\bwo\b|\bmbo\b|"
    r"diplôme|anglais|allemand|maîtrise|compétences|bac\s*\+",
    re.I,
)

REQ_STRONG = re.compile(
    r"experience (?:in|with|of|as|working|within|across|using|on|leading|managing|building|selling|from)\b|experienced|(?:prior|proven|relevant|professional|work|previous|hands-on|demonstrable|solid|strong|significant|extensive|practical|commercial|industry|sales|marketing|some|first|\d\+?|years of|yrs of|minimum of|no) (?:\w+ ){0,2}experience|erfahrung|tapasztalat|experiencia (?:en|como|previa|mínima|demostrable|demostrada|profesional|de al menos)|años de experiencia|experiência (?:em|como|prévia|mínima|profissional|comprovada|de pelo menos)|anos de experiência|\bervaring\b|werkervaring|expérience (?:en|dans|de|significative|professionnelle|réussie|confirmée|similaire|d'au moins|d’au moins)|ans d'expérience|ans d’expérience|certific|zertifi|\bdegree|"
    r"diploma|studium|abschluss|végzettség|licenciatura|titulación|opleiding|diplôme|fluen|proficien|"
    r"\d\s*\+?\s*(?:years?|yrs|jahre?n?|év|años|anos|jaar|ans)\b|kenntnisse|ausbildung|abgeschlossen|"
    r"erforderlich|vorausgesetzt|voraussetzung|\brequired\b|\brequires?\b|\bmust\b|imprescindible|requisito|"
    r"obrigatóri|vereist|exigé|\brequis|szükséges|elvárás|knowledge of|skills in|fluent|fließend|"
    r"(?:english|german|englisch|deutsch|angol|német|inglés|inglês|engels|anglais)\b",
    re.I,
)

REQ_HARD = re.compile(
    r"experience (?:in|with|of|as|working|within|across|using|on|leading|managing|building|selling|from)\b|experienced|(?:prior|proven|relevant|professional|work|previous|hands-on|demonstrable|solid|strong|significant|extensive|practical|commercial|industry|sales|marketing|some|first|\d\+?|years of|yrs of|minimum of|no) (?:\w+ ){0,2}experience|erfahrung|tapasztalat|experiencia (?:en|como|previa|mínima|demostrable|demostrada|profesional|de al menos)|años de experiencia|experiência (?:em|como|prévia|mínima|profissional|comprovada|de pelo menos)|anos de experiência|\bervaring\b|werkervaring|expérience (?:en|dans|de|significative|professionnelle|réussie|confirmée|similaire|d'au moins|d’au moins)|ans d'expérience|ans d’expérience|certific|zertifi|\bdegree|diploma|studium|abschluss|végzettség|licenciatura|"
    r"titulación|opleiding|diplôme|fluen|fließend|\d\s*\+?\s*(?:years?|yrs|jahre?n?|év|años|anos|jaar|ans)\b",
    re.I,
)

COMPANY_CUE = re.compile(
    r"\bfounded\b|\bheadquarter|\bleading\b|\bleader\b|\bworld'?s?\b|\bglobal\b|\bemployees\b|\bcountries\b|"
    r"\bour (?:mission|vision|company|clients|customers|team|products|brands?)\b|\bwe are (?:a|an|the|one)\b|"
    r"\bwe(?:'|’)re (?:a|an|the|one)\b|\bwe (?:help|build|create|make|provide|offer|deliver|operate)\b|"
    r"gegründet|\bführende[rn]?\b|weltweit|\bmitarbeitende|\bmitarbeiter(?:innen)?\b|\bwir sind\b|unternehmen|"
    r"vezető|világ|munkatárs(?:sal|aink)|vállalat|\bcég|"
    r"\blíder\b|fundad[ao]|empleados|\bsomos\b|empresa|colaboradores|"
    r"funcionários|\bsomos\b|"
    r"opgericht|\bwij zijn\b|\bwe zijn\b|medewerkers|wereldwijd|organisatie|bedrijf|"
    r"\bfondée?\b|\bnous sommes\b|collaborateurs|\bleader\b|entreprise|%",
    re.I,
)

COMPANY_SENTENCE = re.compile(
    r"^(?:[A-Z0-9][\w&®.'’\- ]{0,50}?\s(?i:is|ist|es|é|est|is een)\s(?i:a|an|the|one of|ein|eine|der|die|"
    r"das|un|una|el|la|um|uma|o|een|de|het|le|l'|l’)\b"
    r"|(?i:we(?:'|’)re|we are)\s+[A-Z]"
    r"|(?i:wir sind)\s+(?i:ein|eine|der|die|das)\b"
    r"|(?i:somos)\s+(?i:un|una|el|la|uma|um|a|o)\b"
    r"|(?i:our client|unser kunde|nuestro cliente|o nosso cliente|onze klant|notre client)\b)"
)

BULLET = re.compile(
    r"^\s*(?:[•·▪◦●○■□►▶➢➤✓✔☑❖♦◆→⁃∙‣⦁*+»>~]+|[-–—]+(?=\s|[A-ZÀ-Þa-zß-ÿ])|\(?\d{1,2}[.)](?=\s)|\(?[a-h]\)(?=\s))\s*"
)
SYMBOL_PREFIX = re.compile(r"^[\W_]+", re.U)
UNDERLINE = re.compile(r"^\s*[-=_–—*~]{3,}\s*$")
TRAILING_PUNCT = re.compile(r"[\s.,;:!?·•–—\-_/|]+$")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])[\"”’)]?\s+(?=[\"“(¿¡]?[A-ZÀ-ÞŐŰ0-9])")
ABBREV_END = re.compile(
    r"(?:\b(?:e\.g|i\.e|z\.b|bzw|ca|approx|incl|inkl|etc|dr|mr|mrs|ms|prof|min|max|vs|nr|no|st|u\.a|o\.a|"
    r"bijv|evt|ggf|usw|sr|sra|dra|ex|resp|dzt|kb|pl|stb|ill|ld|tel|abs|art|vgl)\.|\b[A-Z]\.|\b\d{1,2}\.)$",
    re.I,
)
LEADIN_END = re.compile(r":\s*$")


# ---------------------------------------------------------------- text helpers

def _base(c: str) -> str:
    """Lower-case one character and drop its accent, keeping the length at one character."""
    lc = c.lower()
    if len(lc) != 1:
        lc = c
    if lc in "’´`‘":
        return "'"
    d = unicodedata.normalize("NFKD", lc)
    base = "".join(ch for ch in d if not unicodedata.combining(ch))
    return base if len(base) == 1 else lc


_FOLD_TABLE: dict = {}


def _fold(s: str) -> str:
    """Lower-case, accent-free copy of s with exactly the same length (indexes stay valid)."""
    if s.isascii():
        return s.lower()
    for c in set(s):
        if ord(c) not in _FOLD_TABLE:
            _FOLD_TABLE[ord(c)] = _base(c)
    return s.translate(_FOLD_TABLE)


def _tokens(s: str) -> tuple:
    f = _fold(s).replace("'", "")
    return tuple(re.findall(r"[a-z0-9&]+", f))


def _parse_vocab(block: str) -> list:
    out = []
    for part in re.split(r"[|\n]", block):
        p = part.strip()
        if p:
            out.append(p)
    return out


def _build_vocab():
    entries = {}
    for cat, block in (("role", ROLE_STRONG), ("role_weak", ROLE_WEAK), ("req", REQUIREMENTS), ("stop", STOP),
                       ("company", COMPANY), ("meta", META)):
        for p in _parse_vocab(block):
            t = _tokens(p)
            if t and t not in entries:
                entries[t] = (cat, p)
    by_squash = {"".join(t): v[0] for t, v in entries.items()}
    ordered = sorted(entries.items(), key=lambda kv: -len(kv[0]))
    return entries, by_squash, ordered


_ENTRIES, _BY_SQUASH, _ORDERED = _build_vocab()
_BY_FIRST = {}
for _entry, _val in _ORDERED:
    _BY_FIRST.setdefault(_entry[0], []).append((_entry, _val))


def _inline_pattern():
    alts = []
    for p in sorted({v[1] for v in _ENTRIES.values()}, key=len, reverse=True):
        f = _fold(p)
        f = re.escape(f).replace("'", "'?").replace(r"\-", "-?").replace(r"\ ", r"[\s\-]+")
        alts.append(f)
    return re.compile(r"(?:" + "|".join(alts) + r")")


_INLINE = _inline_pattern()
_UPPER = re.compile(r"[A-ZÀ-ÞŐŰ]")


def _clean_text(text: str) -> str:
    t = text or ""
    if not isinstance(t, str):
        t = str(t)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    if "<" in t and re.search(r"</?(?:p|div|li|ul|ol|br|strong|b|h\d|span|em)\b", t, re.I):
        t = re.sub(r"<\s*(?:br|/p|/div|/li|/h\d|/ul|/ol)\s*/?>", "\n", t, flags=re.I)
        t = re.sub(r"<\s*li[^>]*>", "\n• ", t, flags=re.I)
        t = re.sub(r"<[^>]+>", " ", t)
    if "&" in t:
        t = html.unescape(t)
    t = t.replace(" ", " ").replace("﻿", "").replace("​", "").replace("‍", "")
    t = re.sub(r"[ \t\f\v]+", " ", t)
    # a description cut off mid-sentence by the source: end it at the last clause boundary of its last line
    t = t.rstrip()
    if t and re.search(r"[A-Za-zÀ-ÿőű0-9,]$", t):
        last_line = t[t.rfind("\n") + 1:]
        if len(last_line.split()) >= 6 and not BULLET.match(last_line):
            k = max(last_line.rfind(". "), last_line.rfind("; "), last_line.rfind("! "), last_line.rfind("? "))
            if k > 20 and len(last_line) - k < 150:
                t = t[: len(t) - len(last_line) + k + 1]
            else:
                t = re.sub(r"[,\s]*\S+$", "", t) + "…"
    # P&G career site: "Job LocationMADRID OFFICEJob DescriptionWe are …"
    t = re.sub(r"^\s*Job Location(.{0,80}?)Job Description", r"Job Location: \1\n", t)
    # "… as seguintes Funções: – Elaborar …; – Efectuar …" -> a list on its own lines
    t = re.sub(r":\s+(?=[–—•]\s+[A-ZÀ-ÞŐŰ])", ":\n", t)
    t = re.sub(r"(?<=[a-zà-ÿ]):(?=[A-ZÀ-Þ][a-zà-ÿ])", ": ", t)
    # glued sentences: "website.As an Account" -> "website. As an Account"
    t = re.sub(r"([a-zà-ÿőű)]{2}[.!?])([A-ZÀ-ÞŐŰ][a-zà-ÿőű])", r"\1 \2", t)
    return t


def _mark_inline_headings(t: str) -> str:
    """Put headings that sit inside a line ("… DutiesSupport the sales team", "Requirements: 3-5 év …",
    "O que vais fazer – Operar …") on their own line, followed by ':'."""
    f = _fold(t)
    if len(f) != len(t):
        return t
    out, last = [], 0
    for up in _UPPER.finditer(t):
        if up.start() < last:
            continue
        m = _INLINE.match(f, up.start())
        if not m:
            continue
        s, e = m.start(), m.end()
        orig = t[s:e]
        if not orig[:1].isupper():
            continue
        prev = t[s - 1] if s > 0 else "\n"
        prev2 = t[s - 2] if s > 1 else "\n"
        nxt = t[e:e + 1]
        if nxt and (nxt.islower() or nxt.isdigit()):
            continue
        rest = t[e:e + 4]
        glued = bool(re.match(r"[A-ZÀ-ÞŐŰ][a-zà-ÿőű]", rest))
        before_ok = (
            prev == "\n"
            or prev in ".!?)]»\"”"
            or (prev == " " and (prev2 in ".!?:;)]\n»\"”" or unicodedata.category(prev2).startswith("S")))
            or (glued and (prev.isalpha() or prev == " "))
        )
        run_on = False
        if (not before_ok and prev == " " and prev2.isalpha() and re.match(r" [A-ZÀ-ÞŐŰ][a-zà-ÿőű]", rest)
                and not re.search(r"[.!?:;\n]", t[max(0, s - 80):s])):
            # run-on lists without bullets: "… ongoing training Requirements Fluent English …"
            word_before = t[:s].split()[-1] if t[:s].split() else ""
            cat = _ENTRIES.get(_tokens(orig), ("", ""))[0]
            run_on = (cat in ("role", "req", "stop", "company") and not _RUN_ON_KEEP.match(word_before)
                      and (len(orig.split()) >= 2 or "/" in orig or len(orig) >= 8))
        if not before_ok and not run_on:
            continue
        after_ok = run_on or (
            re.match(r"\s*[:?]", rest) is not None
            or glued
            or re.match(r"\s+[–—-]\s", rest) is not None
            or re.match(r"[ \t]*\n", rest) is not None
            or re.match(r"\s*[•·▪]", rest) is not None
        )
        if not after_ok and prev == " " and (prev2 in ".!?" or unicodedata.category(prev2).startswith("S")) and re.match(r" [A-ZÀ-ÞŐŰ][a-zà-ÿőű]", rest):
            # "… extension. Responsibilities/Tasks Inspect and test …": only distinctive headings
            cat = _ENTRIES.get(_tokens(orig), ("", ""))[0]
            after_ok = cat in ("role", "req", "stop") and (len(orig.split()) >= 2 or "/" in orig or len(orig) >= 10)
        if not after_ok:
            continue
        # A heading already alone on its line needs no change.
        line_start = t.rfind("\n", 0, s) + 1
        line_end = t.find("\n", e)
        line_end = len(t) if line_end < 0 else line_end
        if t[line_start:s].strip() == "" and re.fullmatch(r"\s*[:?]?\s*", t[e:line_end] or ""):
            continue
        out.append(t[last:s])
        out.append("\n" + orig + ":\n")
        j = e
        mm = re.match(r"\s*[:?]\s*|\s+(?=[–—-]\s)", t[e:])
        if mm:
            j = e + mm.end()
        last = j
    if not out:
        return t
    out.append(t[last:])
    return "".join(out)


def _strip_heading_decor(line: str) -> tuple:
    s = line.strip()
    s = re.sub(r"^[#*_>\s]+|[#*_\s]+$", "", s)
    s = SYMBOL_PREFIX.sub("", s)
    s = re.sub(r"[\s\W_]+$", lambda m: m.group(0) if m.group(0).strip() in (":", "?") else
               (":" if ":" in m.group(0) else ""), s)
    colon = s.endswith(":") or s.endswith("?")
    s = s.rstrip(":?").strip()
    s = s.lstrip("¿¡").strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s) or s
    return s, colon


def _classify_heading(line: str, underlined: bool = False):
    """Return (category, strong_layout) if the line is a heading, else None. category may be 'unknown'."""
    raw = line.strip()
    if not raw or len(raw) > 80 or BULLET.match(raw) and not re.match(r"^\s*[#*]", raw):
        return None
    if re.search(r"[.!;,]$", raw) and not raw.endswith("..."):
        return None
    s, colon = _strip_heading_decor(raw)
    if not s:
        return None
    toks = _tokens(s)
    if not toks or len(toks) > 10:
        return None
    letters = [c for c in s if c.isalpha()]
    caps = bool(letters) and all(c.isupper() for c in letters) and len(letters) > 3
    strong_layout = colon or caps or underlined
    # exact match / glued caps ("YOURMISSION")
    cat = _BY_SQUASH.get("".join(toks))
    if cat:
        return cat, strong_layout
    for entry, (c, _p) in _BY_FIRST.get(toks[0], ()):
        n = len(entry)
        if len(toks) > n and toks[:n] == entry and len(toks) <= n + 7:
            if toks[n] in CONNECTORS or colon or caps or underlined:
                return c, strong_layout
    # "About <Company>", "Über <X>", "Sobre <X>", "Over <X>", "À propos de <X>", "Why <X>?", "Warum <X>?"
    if 2 <= len(toks) <= 5 and toks[0] in ("about", "uber", "sobre", "over", "a propos") and len(raw) <= 50:
        return "company", strong_layout
    if 2 <= len(toks) <= 4 and toks[0] in ("why", "warum", "pourquoi", "porque", "por", "waarom") and colon:
        return "stop", strong_layout
    if len(toks) <= 7 and len(s) <= 60 and (colon or caps or underlined):
        if not re.search(r"\d{3,}|@|https?:", s):
            return _guess_unknown(s), True
    return None


_GUESS_REQ = re.compile(
    r"\b(?:profil\w*|profile|perfil|profiel|qualif\w*|requirements?|anforderung\w*|mitbring\w*|bring|bringst|"
    r"need|looking for|skills|experience|erfahrung|elvárás\w*|requisit\w*|vereist\w*|passt du|ideal candidate|"
    r"who you are|you have|you are|kompetenc\w*|competenc\w*|competences|voraussetzung\w*|formacao|formacion)\b", re.I)
_GUESS_ROLE = re.compile(
    r"\b(?:job|role|rolle|aufgabe\w*|tasks?|duties|responsibilit\w*|tätigkeit\w*|feladat\w*|funç\w*|"
    r"funcion\w*|tarefa\w*|taken|werkzaamheden|missions?|day to day|you'?ll do|you will do|atividades|actividades|"
    r"activites|teendők)\b", re.I)
_GUESS_STOP = re.compile(
    r"\b(?:offer\w*|benefits?|perks|bieten|angebot|vorteile|ofrecemos|oferecemos|bieden|kínál\w*|avantages|"
    r"apply|bewerb\w*|salary|gehalt|nice|offre|oferta|aanbod|ajánlat\w*|recrutement|fantastique|sollicit\w*|procedure|process|prozess|proceso|processo|recruit\w*|"
    r"jelentkez\w*|contact|kontakt)\b", re.I)


def _guess_unknown(s: str) -> str:
    s = s + " " + _fold(s)
    if _GUESS_STOP.search(s):
        return "stop_guess"
    if _GUESS_REQ.search(s):
        return "req_guess"
    if _GUESS_ROLE.search(s):
        return "role_guess"
    return "unknown"


def _truncate(s: str, limit: int = MAX_LEN) -> str:
    if len(s) <= limit:
        return s
    cut = s[: limit - 1]
    sp = cut.rfind(" ")
    if sp >= limit * 0.5:
        cut = cut[:sp]
    cut = re.sub(r"[\s,;:–—\-/(&]+$", "", cut)
    cut = re.sub(r"\s+(?:and|or|und|oder|y|o|e|ou|en|of|és|vagy|et|the|a|an|der|die|das|de|la|le|el|het|van|"
                 r"in|to|for|with|mit|für|con|para|com|met|voor|avec|pour)$", "", cut, flags=re.I)
    return cut + "…"


def _first_sentence(s: str) -> str:
    for m in re.finditer(r"[.!?;](?=\s+[A-ZÀ-ÞŐŰ])", s):
        head = s[: m.start()]
        if ABBREV_END.search(head + "."):
            continue
        if len(head.split()) >= 3:
            return head
        break
    return s


def _split_sentences(text: str) -> list:
    out = []
    for para in re.split(r"\n+", text):
        para = para.strip()
        if not para:
            continue
        parts = SENTENCE_SPLIT.split(para)
        buf = ""
        for p in parts:
            buf = (buf + " " + p).strip() if buf else p
            if ABBREV_END.search(buf):
                continue
            out.append(buf)
            buf = ""
        if buf:
            out.append(buf)
    return out


def _clean_item(s: str, title: str = "") -> str:
    s = BULLET.sub("", s, count=1)
    s = SYMBOL_PREFIX.sub("", s) if not re.match(r"^[\"“(0-9€$£+<>]", s) else s
    s = re.sub(r"\s+", " ", s).strip()
    # drop a heading word glued in front ("Főbb feladatok A kiszállításra …")
    toks = _tokens(s)
    for entry, (_c, _p) in (_BY_FIRST.get(toks[0], ()) if toks else ()):
        n = len(entry)
        if 1 < n < len(toks) and toks[:n] == entry and _c in ("role", "req"):
            words = s.split()
            if len(words) > n + 2 and words[n][:1].isupper():
                s = " ".join(words[n:])
            break
    # "Label: text" -> text, when the label is short and the text long enough
    m = re.match(r"^([^:]{2,40}):\s+(.+)$", s)
    if m and len(m.group(1).split()) <= 4 and len(m.group(2).split()) >= 4 and not re.search(r"\d", m.group(1)):
        s = m.group(2)
        s = s[0].upper() + s[1:] if s[:1].islower() else s
    s = _first_sentence(s)
    s = TRAILING_PUNCT.sub("", s).strip()
    s = s.strip("\"“”'")
    if s.endswith("...") or s.endswith("…"):
        s = s.rstrip(".… ").strip()
    if title:
        tt = set(_tokens(title)) | {"m", "f", "w", "d", "x", "div", "all", "genders", "speaking", "remote", "hybrid"}
        st = _tokens(s)
        if st and sum(1 for t in st if t in tt) >= 0.7 * len(st):
            return ""
    if s[:1].islower():
        s = s[0].upper() + s[1:]
    return _truncate(s)


def _good_item(s: str, kind: str) -> bool:
    if not s or len(s.split()) < 2 or len(s) < 6:
        return False
    if BOILERPLATE.search(s):
        return False
    if kind == "req" and NICE_TO_HAVE.search(s):
        return False
    if re.fullmatch(r"[\W\d_]+", s):
        return False
    if META_LINE.match(s) and ":" in s[:40]:
        return False
    if s.count(",") >= 4 and len(s.split()) <= 2.5 * (s.count(",") + 1):  # keyword tag list
        return False
    if _classify_heading(s) and len(s.split()) <= 4:
        return False
    return True


def _subheading_like(raw: str) -> bool:
    """A sub-heading inside a list ("• Technical & Administrative Management")."""
    s = BULLET.sub("", raw.strip(), count=1).strip()
    words = s.split()
    if not 3 <= len(words) <= 5 or re.search(r"[\d.,;:!?]", s) or any(_LANG_WORD.match(w) for w in words):
        return False
    small = ("&", "and", "und", "y", "e", "et", "en", "és", "of", "de", "der", "-", "–", "/")
    return all(w[:1].isupper() or w.lower() in small for w in words)


# ---------------------------------------------------------------- section parsing

class _Section:
    __slots__ = ("cat", "strength", "lines", "index")

    def __init__(self, cat, strength, index):
        self.cat, self.strength, self.lines, self.index = cat, strength, [], index


def _split_inline_bullets(line: str) -> list:
    """'a • b • c' -> ['a', '• b', '• c']; '– a – b' -> ['– a', '– b']."""
    parts = [line]
    if re.search(r"\s[•▪●]\s|\s·\s", line):
        parts = re.split(r"\s+(?=[•▪●·]\s)", line)
        if len(parts) > 1 and not BULLET.match(parts[0]):
            parts[0] = "• " + parts[0]
    out = []
    for p in parts:
        if re.match(r"^\s*[–—-]\s", p) and re.search(r"\s[–—]\s+(?=[A-ZÀ-ÞŐŰ])", p):
            out.extend(re.split(r"\s+(?=[–—]\s+[A-ZÀ-ÞŐŰ])", p))
        else:
            out.append(p)
    return out


def _parse(text: str, title: str):
    t = _mark_inline_headings(text)
    raw_lines = t.split("\n")
    lines = []
    for i, ln in enumerate(raw_lines):
        lines.append(ln.rstrip())
    sections = [_Section("preamble", 0, 0)]
    cur = sections[0]
    n = len(lines)
    i = 0
    while i < n:
        ln = lines[i].strip()
        if not ln or UNDERLINE.match(ln):
            i += 1
            continue
        nxt = ""
        j = i + 1
        while j < n and not lines[j].strip():
            j += 1
        if j < n:
            nxt = lines[j].strip()
        underlined = bool(UNDERLINE.match(nxt)) if nxt else False
        h = _classify_heading(ln, underlined)
        prefix_rest = None
        if h is None:
            m = re.match(r"^([^:•]{2,45}):\s*(\S.*)$", ln)
            if m and not BULLET.match(ln):
                h2 = _classify_heading(m.group(1) + ":")
                if h2 and h2[0] in ("role", "role_weak", "req", "stop", "company", "meta"):
                    h, prefix_rest = h2, m.group(2)
        if (h is None and ln.endswith(":") and nxt and BULLET.match(nxt) and len(ln) < 200
                and cur.cat in ("preamble", "other", "company")):
            # "… para exercer as seguintes Funções:" followed by a list
            g = _guess_unknown(ln)
            if g in ("role_guess", "req_guess"):
                h = (g, False)
        if h is not None:
            cat, strong_layout = h
            if cat == "meta":
                i += 1
                if prefix_rest is None and nxt and len(nxt) < 40 and _classify_heading(nxt) is None:
                    i = j + 1
                continue
            if cat == "unknown":
                # sub-headings inside a section are skipped; layout-strong unknown headings end the section
                if cur.cat != "preamble" and strong_layout and cur.lines:
                    cur = _Section("other", 0, len(sections))
                    sections.append(cur)
                i += 1
                continue
            norm = {"role_weak": "role", "role_guess": "role", "req_guess": "req", "stop_guess": "stop"}.get(cat, cat)
            strength = 1 if cat in ("role_weak", "role_guess", "req_guess") else 2
            if cur.cat == norm and (prefix_rest is not None or not cur.lines):
                # "Experience: …" label lines inside a list stay in that list
                cur.strength = max(cur.strength, strength)
            else:
                cur = _Section(norm, strength, len(sections))
                sections.append(cur)
            if prefix_rest:
                cur.lines.extend(_split_inline_bullets(prefix_rest))
            i += 1
            continue
        if title and _fold(ln) == _fold(title.strip()):
            i += 1
            continue
        cur.lines.extend(_split_inline_bullets(ln))
        i += 1
    return sections


_CONT_END = re.compile(r"(?:[,\-–(/&]|\b(?:and|or|und|oder|és|vagy|y|o|e|ou|en|of|et|the|a|an|der|die|das|"
                       r"des|de|del|da|do|la|le|el|het|van|in|to|for|with|mit|für|con|para|com|met|voor|avec|"
                       r"pour|zur|zum|im|am|a|az))$", re.I)


def _section_items(sec: _Section, title: str):
    """Return (items, has_bullets) for a section. Items are raw strings (not yet cleaned)."""
    entries = []  # [text, is_bullet]
    for ln in sec.lines:
        s = ln.strip()
        if not s:
            continue
        is_b = bool(BULLET.match(s)) or bool(re.match(r"^[^\w\s\"“(€$£]", s) and len(s) > 3)
        if entries and not is_b:
            prev = entries[-1]
            if prev[1] and (s[:1].islower() or _CONT_END.search(prev[0].rstrip())) and not re.search(
                    r"[.!?;:]$", prev[0].rstrip()):
                prev[0] = prev[0].rstrip() + " " + s
                continue
        entries.append([s, is_b])
    has_bullets = sum(1 for e in entries if e[1]) >= 1
    items = []
    if has_bullets:
        items = [e[0] for e in entries if e[1]]
    else:
        for e in entries:
            if LEADIN_END.search(e[0]):
                continue
            for sent in _split_sentences(e[0]):
                if LEADIN_END.search(sent):
                    continue
                if sent.count("; ") >= 2:
                    items.extend(p for p in sent.split("; ") if p.strip())
                elif len(sent) > 40 and _glued_split(sent):
                    # bullets glued together: "…operational levelProcess customer orders…"
                    items.extend(_glued_split(sent))
                elif len(sent) > 250 and not re.search(r"[.!?;]\s", sent):
                    items.extend(_split_run_on(sent))
                else:
                    items.append(sent)
    return items, has_bullets


_GLUED = re.compile(r"(?<=[a-zà-ÿőű)])(?=[A-ZÀ-ÞŐŰ][a-zà-ÿőű]{2,}\s)")

_CAMEL_OK = {
    "powerpoint", "hubspot", "youtube", "wordpress", "javascript", "typescript", "github", "gitlab", "sharepoint",
    "onedrive", "playstation", "mcdonald", "salesforce", "linkedin", "tiktok", "pagerduty", "paypal", "openai",
    "devops", "fintech", "bigquery", "postgresql", "mysql", "mongodb", "dynamodb", "netsuite", "suitescript",
    "photoshop", "indesign", "aftereffects", "premierepro", "smartrecruiters", "doubleclick", "mailchimp",
}


def _glued_split(sent: str) -> list:
    cuts = []
    for m in _GLUED.finditer(sent):
        k = m.start()
        a = re.search(r"[\w'’-]+$", sent[:k])
        b = re.match(r"[\w'’-]+", sent[k:])
        word = ((a.group(0) if a else "") + (b.group(0) if b else "")).lower()
        if word in _CAMEL_OK or len(a.group(0) if a else "") < 3:
            continue
        cuts.append(k)
    if not cuts:
        return []
    parts, last = [], 0
    for k in cuts:
        parts.append(sent[last:k])
        last = k
    parts.append(sent[last:])
    return [p.strip() for p in parts if p.strip()]


_RUN_ON_KEEP = re.compile(
    r"^(?:the|a|an|in|at|for|with|of|to|and|or|via|on|across|from|by|like|our|your|their|its|der|die|das|den|dem|"
    r"im|am|bei|mit|für|und|oder|von|zu|zum|zur|de|del|la|el|los|las|en|con|y|o|da|do|na|no|em|com|e|ou|het|van|"
    r"met|voor|bij|op|le|les|des|du|et|avec|pour|az|és)$",
    re.I,
)


_LANG_WORD = re.compile(
    r"^(?:english|dutch|french|german|spanish|italian|portuguese|polish|czech|slovak|hungarian|danish|swedish|"
    r"norwegian|finnish|russian|turkish|arabic|chinese|japanese|greek|romanian|flemish|europe\w*|eu|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|may|june|july|"
    r"august|september|october|november|december)$",
    re.I,
)


def _split_run_on(sent: str) -> list:
    """Split a list whose bullets were lost ("… facility Troubleshoot faults … Check units …")."""
    words = sent.split(" ")
    out, cur = [], []
    for k, w in enumerate(words):
        nxt = words[k + 1] if k + 1 < len(words) else ""
        if (cur and re.match(r"^[A-ZÀ-ÞŐŰ][a-zà-ÿőű\-'’]+$", w) and re.match(r"^[a-zà-ÿőű]", nxt)
                and not _LANG_WORD.match(w)
                and re.search(r"[a-zà-ÿőű0-9)]$", cur[-1]) and not _RUN_ON_KEEP.match(cur[-1]) and len(cur) >= 3):
            out.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def _pick(items, kind, title, limit=MAX_ITEMS, seen=None):
    out = []
    seen = set() if seen is None else seen
    for raw in items:
        if _subheading_like(raw):
            continue
        c = _clean_item(raw, title)
        if not _good_item(c, kind):
            continue
        key = _fold(c)[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) >= limit:
            break
    return out


def _best_section(sections, cat, title, kind):
    cands = []
    for s in sections:
        if s.cat != cat:
            continue
        items, has_b = _section_items(s, title)
        if not has_b:
            # prose under a heading: keep the sentences that actually say what the heading promises
            if kind == "req":
                items = [it for it in items if REQ_CUE.search(it) and not _is_company_sentence(it)]
            else:
                items = [it for it in items if not _is_company_sentence(it) and not REQ_STRONG.search(it)]
        picked = _pick(items, kind, title)
        if picked:
            cands.append((has_b, min(len(picked), 2), s.strength, -s.index, picked))
    if not cands:
        return []
    cands.sort(key=lambda c: c[:4], reverse=True)
    return cands[0][4]


# ---------------------------------------------------------------- fallbacks

def _is_company_sentence(s: str) -> bool:
    if ROLE_CUE.search(s) and not re.match(r"^(?:we are|we're|wir sind|somos|nous sommes)\b", s, re.I):
        return False
    return bool(COMPANY_CUE.search(s) or COMPANY_SENTENCE.match(s))


def _fallback_role(sections, title, skip=("company", "stop", "req")):
    sents = []
    for s in sections:
        if s.cat in skip:
            continue
        for ln in s.lines:
            sents.extend(_split_sentences(BULLET.sub("", ln.strip(), count=1)))
    good = []
    for idx, s in enumerate(sents):
        st = s.strip()
        if len(st.split()) < 4 or LEADIN_END.search(st) and len(st.split()) < 8:
            continue
        if META_LINE.match(st) and ":" in st[:40]:
            continue
        if BOILERPLATE.search(st) or NICE_TO_HAVE.search(st):
            continue
        if re.fullmatch(r"[\w\- ,#/]+", st) and st.count(",") >= 4:  # keyword tag lists
            continue
        if not _good_item(_clean_item(st, title), "role"):
            continue
        good.append((idx, st))
    if not good:
        return []
    title_toks = {t for t in _tokens(title) if len(t) > 3}

    def score(st):
        sc = 0
        if ROLE_CUE.search(st):
            sc += 3
        if title_toks and title_toks & set(_tokens(st)):
            sc += 2
        if _is_company_sentence(st):
            sc -= 4
        elif FIRST_PLURAL.search(st) and not ROLE_CUE.search(st):
            sc -= 2
        if REQ_STRONG.search(st):
            sc -= 3
        elif REQ_CUE.search(st):
            sc -= 1
        if st.rstrip().endswith("?"):
            sc -= 2
        return sc

    scored = [(score(st), idx, st) for idx, st in good]
    best = [x for x in scored if x[0] >= 2]
    short_text = sum(len(st) for _i, st in good) < 600
    plain = [x[2] for x in scored if x[0] >= 0]
    if short_text and plain:
        # teaser-length texts: the first plain sentences are the best summary there is
        picks = plain[:2]
    elif short_text and not best:
        picks = [x[2] for x in scored if not _is_company_sentence(x[2]) and not REQ_STRONG.search(x[2])][:2]
    elif best:
        first = min(best, key=lambda x: x[1])
        picks = [first[2]]
        follow = [x for x in scored if x[1] > first[1] and x[0] >= 0 and not _is_company_sentence(x[2])]
        if follow and follow[0][1] - first[1] <= 2:
            picks.append(follow[0][2])
    else:
        rest = [x for x in scored if x[0] >= 0]
        if not rest:
            return []
        picks = [x[2] for x in rest[:2]]
    return _pick(picks, "role", title, limit=2)


def _fallback_requirements(sections, title, exclude):
    sents = []
    for s in sections:
        if s.cat == "role":
            # long task lists sometimes run on into the must-haves without a heading
            items, _hb = _section_items(s, title)
            sents.extend(it for it in items[MAX_ITEMS:] if REQ_HARD.search(it))
            continue
        if s.cat in ("company", "stop"):
            continue
        for ln in s.lines:
            sents.extend(_split_sentences(BULLET.sub("", ln.strip(), count=1)))
    picks = []
    for st in sents:
        if len(st.split()) < 2 or not REQ_CUE.search(st):
            continue
        if NICE_TO_HAVE.search(st) or BOILERPLATE.search(st):
            continue
        if (_is_company_sentence(st) or FIRST_PLURAL.search(st)) and not re.search(
                r"\b(?:you|your|du|dein\w*|sie|ihre?|tu|tus|você|vous|votre|jij|je|jouw|te|ti|rendelkezel|vagy)\b|"
                r"\bexperience|erfahrung|tapasztalat|experiencia|experiência|ervaring|expérience", st, re.I):
            continue
        if META_LINE.match(st) and ":" in st[:40]:
            continue
        if re.fullmatch(r"[\w\- ,#/]+", st) and st.count(",") >= 4:
            continue
        picks.append(st)
    seen = {_fold(x)[:60] for x in exclude}
    return _pick(picks, "req", title, seen=seen)


_ARTICLE = re.compile(
    r"^(?:the|this|it|a|an|o|os|as|el|la|los|las|lo|le|les|l'|der|die|das|dies\w*|es|het|de|dit|deze|ez|az|"
    r"esta|este|esse|essa|cette|ce|our|my|your|unser\w*|nuestr\w+|nosso|nossa|onze|notre)$",
    re.I,
)


def _named_subject(sent: str) -> bool:
    """'Farfetch is a …' / 'The Coca-Cola Company is …' yes; 'O foco principal é a …' / 'This role is a …' no."""
    m = re.match(r"^(.{1,60}?)\s(?:is|are|ist|sind|es|é|est|is een)\s", sent)
    if not m:
        return True
    words = m.group(1).split()
    if not words or not _ARTICLE.match(words[0]):
        return True
    return any(w[:1].isupper() or any(c.isdigit() for c in w) for w in words[1:])


def _company_info(sections, text):
    for s in sections:
        if s.cat == "preamble":
            first = []
            for ln in s.lines[:4]:
                first.extend(_split_sentences(ln.strip()))
            # "X is a leading …" / "We're Fever, the world's leading …" among the first sentences
            for sent in first[:3]:
                if (COMPANY_SENTENCE.match(sent) and len(sent.split()) >= 5 and not ROLE_CUE.search(sent)
                        and not sent.rstrip().endswith("?") and _named_subject(sent)
                        and not BOILERPLATE.search(sent) and not NICE_TO_HAVE.search(sent)):
                    return _short_company(sent)
        elif s.cat == "company":
            for ln in s.lines[:3]:
                for sent in _split_sentences(BULLET.sub("", ln.strip(), count=1)):
                    if (len(sent.split()) >= 5 and not BOILERPLATE.search(sent) and not sent.rstrip().endswith("?")
                            and not re.match(r"^(?:this|these|if|please|the role|in this)\b", sent, re.I)):
                        return _short_company(sent)
    return ""


def _short_company(sent: str) -> str:
    s = re.sub(r"\s+", " ", sent).strip()
    s = re.sub(r"\s+([,.])", r"\1", s)
    s = TRAILING_PUNCT.sub("", s)
    if len(s) > COMPANY_MAX_LEN:
        for sep in (", ", " – ", " - ", "; ", " (", " which ", " that ", " who "):
            k = s.find(sep, 30)
            if 30 <= k <= COMPANY_MAX_LEN - 5:
                s = s[:k]
                break
    return _truncate(TRAILING_PUNCT.sub("", s), COMPANY_MAX_LEN)


# ---------------------------------------------------------------- public API

def _extract(description, title):
    result = {"role": [], "requirements": [], "company_info": ""}
    text = _clean_text(description)
    if not text.strip():
        return result
    title = title if isinstance(title, str) else ""
    sections = _parse(text, title)
    role = _best_section(sections, "role", title, "role")
    reqs = _best_section(sections, "req", title, "req")
    if not role:
        role = _fallback_role(sections, title)
    if not role:
        role = _fallback_role(sections, title, skip=("stop",))
    if not reqs:
        reqs = _fallback_requirements(sections, title, role)
    result["role"] = role[:MAX_ITEMS]
    result["requirements"] = reqs[:MAX_ITEMS]
    result["company_info"] = _company_info(sections, text)
    return result


def extract(description: str, title: str = "") -> dict:
    """Return {"role": [...<=3], "requirements": [...<=3], "company_info": str}. Never raises."""
    try:
        return _extract(description, title)
    except Exception:  # noqa: BLE001 - a fallback must never break the email
        return {"role": [], "requirements": [], "company_info": ""}


__all__ = ["extract"]
