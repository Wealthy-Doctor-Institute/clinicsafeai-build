"""Closed classes of clinical English that detectors take for identifiers (2026-12-22).

Only classes with few members belong here: professional credentials, the words that names of departments
and services are made of, people a disease, sign or instrument is named after, makers and brands of
devices and vaccines, common abbreviations. Everything open-ended (which words can be a name, a town, an
employer) is decided by the words around it, in `deid/refine.py` and `deid/context.py`.
"""

from __future__ import annotations

import re

# -- credentials after a clinician's name -----------------------------------------------------------------
# Kept as written (D-23). Longer forms first, so that "PA-C" is not read as "PA".
_CREDENTIAL_FORMS = """M.D. MD D.O. DO MBBS MBChB BMBS MDCM Ph.D. PhD PharmD Pharm.D. RPh PsyD EdD DDS DMD DPM DVM OD DC DPT DNP
DrPH NP NP-C FNP FNP-C FNP-BC AGNP AGNP-C ANP ANP-BC ACNP ACNP-BC PNP CPNP PMHNP PMHNP-BC WHNP CRNP APRN ARNP APN CNS CNM CRNA
PA PA-C RN R.N. RN-BC BSN MSN LPN LVN RPN CNA RMA CMA CCRN CEN OCN CWOCN CDE CDCES CCDS PT P.T. OT O.T. PTA COTA OTR OTR/L SLP
CCC-SLP RD RDN LDN RT RRT CRT R.T. RDMS RVT RDCS ARRT CNMT LCSW LICSW LMSW LSW LCSW-R MSW BSW LPC LPCC LMFT LMHC LAC CADC BCBA MPH
MHA MBA MHS MS MA MEd BS BA FACP FACS FACR FACC FACOG FACEP FAAP FAAFP FAAN FCCP FRCPC FRCSC FRCP FRCS CCFP CCFP-EM FASN AuD
FRACS FRACP FRACGP FANZCA FRANZCOG MRCP MRCS MRCGP FRCA FRCEM MBBCh MBBChir FAASM FAAOS FAANS FASCRS FHM SFHM FAAEM FIDSA CCC-A RPSGT RST CGC LCGC RDH COA COT COMT CTRS CCLS LMT CSCS OCS CHT CLT CWS ATC CCM ACM CPC CPhT EMT EMT-P NREMT Esq. Esq""".split()
_CREDENTIAL_FORMS += [f"PGY{sep}{year}" for sep in ("-", "") for year in range(1, 8)]
CREDENTIAL = ("(?:" + "|".join(re.escape(c) for c in sorted(_CREDENTIAL_FORMS, key=len, reverse=True))
              + r"|RT\([A-Z]\))(?![\w])")
# Short ones that are words, states or abbreviations of their own count only after a comma.
CREDENTIAL_ALONE = ("(?:" + "|".join(re.escape(c) for c in sorted(
    (c for c in _CREDENTIAL_FORMS if c not in {"DO", "PA", "MA", "MS", "BA", "BS", "OT", "PT", "RT", "OD", "DC", "RD", "CNS", "CDE",
                                               "RMA", "CMA", "COT", "CLT", "ACM", "ATC", "CEN", "LAC", "CRT", "CPC", "APN", "O.T.", "P.T."}),
    key=len, reverse=True)) + r")(?![\w])")
CREDENTIAL_TAIL = re.compile(r"(?:[ \t]*,?[ \t]*(?:\(?" + CREDENTIAL + r"\)?))+[ \t]*,?$")
CREDENTIALS_ONLY = re.compile(r"[\s,;/()&-]*(?:" + CREDENTIAL + r"[\s,;/()&-]*)+")

TITLE = r"(?:Drs?|DRS?|Doctor|DOCTOR|doctor|dr|Mr|MR|Mrs|MRS|Ms|MS|Miss|MISS|Mx|Prof|Professor|Dra|Sra?|Srta|Mme|Mlle|Herr|Frau)"
TITLE_HEAD = re.compile(r"(?:" + TITLE + r"[ \t]?\.?[ \t]+|" + TITLE + r"\.(?=\w))")
# A role written before a name with no colon: "RN Hosseini", "chaplain Xiuying Ouyang".
ROLE_HEAD = re.compile(
    r"(?:(?i:nurse|chaplain|aide|interpreter|pharmacist|scribe|resident|fellow|intern|midwife|therapist|social worker|"
    r"case manager|charge(?: nurse)?|sitter|surgeon|assistant|adjuster|caseworker|physician|provider|patient|pt|caller)|"
    r"MD|RN|LPN|LVN|CNA|NP|CNM|CRNA|RPh|PharmD|LCSW|MSW|PA-C)[ \t]*:?[ \t]+(?=\S)")

# -- departments, services and generic care words ----------------------------------------------------------
# A name made only of these names no place, employer or person: "Emergency Department", "Appeals
# Department", "Wound Care Clinic". Words that make a facility's own name ("Memorial", "University",
# "Community", "Regional", "Hospital") are left out.
GENERIC_WORDS = frozenset("""
a access active activity acute addendum administration admission admissions admit admitting adolescent adult advanced after allergies allergy ambulatory
and anesthesia anesthesiology appeals appointment appointments approach arthroplasty assessment assist assistance assisted at attending audiology
authorization bariatric bed behavioral bill billing biopsy birth board bone brain breast business bypass call cancer cardiac
cardiology cardiothoracic cardiovascular care case center centre chart check chemotherapy child clearance clerk clinic clinical clinics
collections colorectal comment comments complete complication complications conference consult consultation consults contact control
coordination coordinator core counseling course critical customer daily day delivery dental department dermatology desk
diabetes diagnosis diagnostic diagnostics dialysis digestive directive director discharge disease disorder disorders drain education
elective electronic electrophysiology eligibility emergency endocrine endocrinology endoscopy endotracheal enrollment ent environmental equipment evaluation
exam examination exercise external eye family fall final financial finding findings flow floor follow follow-up followup for form forms front
gastroenterology general genetics geriatric geriatrics group gynecology head health heart hematology hepatology history home hospice hospitalist
hotline hours housekeeping image imaging immunization immunology impression in infectious infusion initial injury inpatient insurance
intake integrated intensive internal interventional intervention investigation joint knee lab labor laboratory left letter level line list
liver local long lung management map maternal medical medication medications medicine member mental message midwifery minimally morning
name neonatal nephrology nerve neurology neurosurgery newborn night note notes notice notification nuclear nurse nursery nursing nutrition
nutritional observation obstetric obstetrics occupational occupation of office on oncology operating operation operations operative ophthalmology or order
orders orthopaedic orthopaedics orthopedic orthopedics other otolaryngology our outpatient pain palliative partial past patient patients pediatric
pediatrics performing perinatal pharmacy phone physical physician physicians plan plastic podiatry policy portal post postoperative postpartum
pre pre-admission pre-op precautions preoperative prescriber prescribing prescription prevention primary prior procedure procedures
processing program progress project protocol provider providers psychiatric psychiatry psychology public pulmonary pulmonology quality
radiation radiology reason reception reconstructive record records recovery referral referrals registration registry rehab rehabilitation relations renal repair
report reports reproductive request research resident resource resources respiratory result results review rheumatology risk room routine same
schedule scheduling screening section service services shift short sign signature site skin sleep social specialist specialists specialties
specialty speech spinal spine sports staff standard step-down sterile stroke study subject substance summary supply support surgery surgical
symptoms system team technician telemetry telephone test testing the thank therapeutic therapy thoracic to tomorrow total transfer transfusion transitional
transplant transport trauma treatment triage tumor ultrasound unit urgent urology usual utilization vaccine vascular vein verbal virtual vision visit
visits vital vitals walk-in ward weekly workstation arm arms leg legs lateral ice dermpath intake d/c f/u w/u c/o s/p h/o r/o bedside max min mod ij cordis school high middle elementary student pupil pupils conjunctiva sclera gait lungs abdomen chest pelvis neck lumbar cervical knees hip ankle wrist elbow shoulder contrast without views bilateral upper lower extremity extremities part chaplain interpreter counselor sitter anes surg asst circ attg hgb hct plt bili gluc trop phos mgmt medic d/w w/ abx meds neg pos negative positive ortho neuro cards pulm nephro heme onc endo derm uro psych peds gyn neurosurg ophtho optho rads path icu well wellness wheelchair with women's wound workers yearly you your
dept depts dysphagia same above comfort device remote anticoagulation memory headache lipid movement fracture continuity fertility travel covid radial ulnar femoral brachial pedal popliteal subclavian jugular carotid apgars thrill bruit bruits trough peak fellow proxy worker workers forearm thigh calf heel toe toes finger fingers scalp cheek flank buttock groin breast plastics oculoplastics optometry orthodontics periodontics endodontics prosthodontics orthotics prosthetics director's mychart enclosure enclosures sincerely regards dear hello hi attn cc bcc fwd re subject
""".split())
# Words that ask or tell in a heading of a letter, a table or a message.
_ACRONYM_WORDS = """
AA L&D M&M H&P T&A D&C I&D PA AVF ABG ACE ACLS ACR ADA ADHD ADL ADLs AED AFB AHA AICD AIDS AIMS AKI ALS AMA AMS ARB ARDS ARF ASA ASAP ASL AVF AVM AVR BAL BIN BIPAP
BLS BM BMD BMI BNP BP BPH BSA BSC BUN CA CABG CAD CBC CBT CCU CDC CEA CHF CKD CLABSI CMP CMS CNS COPD COVID COVID-19 CPAP CPR CPT CRF CRP CRRT CSF CT
CTA CTS CVA CVC CVICU CXR DBP DBT DC DDD DEXA DHS DIP DKA DM DME DNA DNI DNR DOA DOB DOI DOS DRE DSM DVT DX EBL ECG ECHO ECMO ECOG ED
EDD EEG EF EGD EHR EKG EMDR EMG EMR EMS EMT ENT EOB EOMI ER ERCP ESBL ESR ESRD ETA ETOH ETT FBS FDA FFP FHR GETA HOCM HSE EHS ILAE FHT FHX FMLA FNA FOB FOBT
FSBG FUO FVC GAD GBS GCS GERD GFR GI GSW GTT GU GYN HAART HAV HBV HCG HCT HCV HDL HEENT HEP HD HFNC HGB HIIT HIPAA HIV HLA HCPOA HMO HOB HPI HPV
HR HRT HS HSV HTN IJ OD OS OU ICD ICP ICU IDDM IEP IM INR IOP IUD IUGR IV IVC IVDU IVF IVIG IVP JP JVD KUB LAD LAR LBBB LBP LDL LE LFT LFTS LLE
LLL LLQ LMA LMP LOC LOS LP LPM LT LTAC LTC LUE LUL LUQ LVAD LVEF LVH LVM MAP MAR MCA MCL MCP MCV MDD MELD MI MICU MMR MMSE MOCA MRA
MRCP MRI MRSA MS MSSA MTP MVA MVC NAD NC NCS NG NGT NICU NIH NIHSS NKA NKDA NMS NPO NPPV NS NSAID NSR NSTEMI NSVD OA OB OBGYN OCD
OOB OPAT OR ORIF OT OTC PACU PCA PCN PCP PCR PDA PE PEEP PEG PERRLA PET PFT PGY PHQ PICC PICU PID PIP PIV PMH PNA PO POC POD POLST
PPD PPI PPO PR PRBC PRN PROM PSA PSG PSH PT PTA PTSD PTT PVC PVD QA QD QHS QID QT QTC RA RAI RBBB RBC RCA RF RHC RICU RLE RLL RLQ ROM ROS RR
RSV RT RTC RUE RUL RUQ RV RVU SBAR SBP SCD SICU SIDS SIRS SLE SLP SNF SOAP SOB SPECT SSI SSRI STAT STD STEMI STI SVC SVD SVT SW TAH TAVR
TB TBI TBSA TDAP TEE TENS THA TIA TIBC TID TIPS TKA TKR TLC TLSO TMJ TNF TOLAC TPA TPN TSH TTE TUG TURP TX UA UE UGI URI US USPSTF UTI
EPIC ESI EGA STAR TCU PCU IMCU SDU CDU DOU CSU BMT IRF IPR CIR ALF ILF LTACH OSH CTICU NSICU STICU BICU TICU MSICU OMFS WOCN PMR
VAC VAD VBAC VF VNA VP VRE VS VSD VT VTE WBAT WBC WC WNL WHO XR XRAY YMCA YWCA
""".split()
_ACRONYM_WORDS += """PGY RVR POA PCI RAI SI HI AVH VSS CTAB RRR NTND BKA AKA TMA AAA AV SVG LIMA DES BMS DOAC NOAC LMWH IVPB MIVF OGT GETA MAC RSI ROSC PEA TED ITP TTP HUS DIC MGUS CLL CML AML NHL
DLBCL HCC NPC SCC BCC NSCLC SCLC IDC DCIS ILC LCIS GIST RCC ADT SBRT IMRT XRT ID EBV CMV HHV HEP CBD ERCP MRCP TIPS EUS PTC PTBD NMES HEP AROM PROM AAROM MMT WBC BCx UCx GPC GNR VRE CRE MAC PJP CNS
AFib PAF NSTEMI LBBB HFrEF HFpEF LVEDP PASP TAPSE GLS MV TV PFO ASD VSD TOF TGA PDA ROP BPD RDS TTN NEC IVH HIE GBM SAH SDH EDH ICH PCOM MCA ACA ICA VP DBS VNS TMS ECT""".split()
ACRONYMS = frozenset(_ACRONYM_WORDS)
# Of these, the ones that are surnames written in capitals too, with what follows them when they are not.
# (See `ROLE_ACRONYMS` for the ones that speak, call and sign: a service or a person's role, never a name.)
SURNAME_ACRONYMS = {"NG": re.compile(r"(?i)[ /-]?(?:tube|t\b|suction|output|feeds?|feeding|lavage|decompression|placed|placement|to (?:suction|gravity|lis|lcs|lws)|clamped|out\b|in place|removed|/?og\b)"),
                    "TED": re.compile(r"(?i)[ ](?:hose|stockings?|s\b)")}

ROLE_ACRONYMS = frozenset("""AMA APS BMT CCU CDC CDU CICU CIR CM CMS CNS CPS CSU CTICU CVICU CVS DHS DME DO DOU ED EHS EMS EMT ENT EPIC ER FDA GI GU GYN HMO ICU ID ILF ALF IMCU IR IRF
IT LTAC LTACH LTC MD MICU NICU NIH NP NSICU OB OBGYN OMFS OR OSH OT PA PACU PCA PCP PCU PICU PMR PPO PR PT RD RICU RN RT SDU SICU SLP SNF STICU TCU TICU UR VA VNA WHO WOCN YMCA YWCA""".split())

# Learned societies and public bodies: "American College of Rheumatology", "National Cancer Institute".
SOCIETY = re.compile(
    r"(?:the )?(?:American|National|European|Canadian|International|British|World|Society|Association|Centers|U\.?S\.?|United States|Infectious)\b"
    r"(?:[ ,]+[\w&.'-]+){0,7}?[ ](?:College|Association|Society|Academy|Institutes?|Board|Foundation|Network|Organization|Commission|League|"
    r"Council|Administration|Task Force|Medicine|Prevention|Rheumatology|Cardiology|Surgeons|Physicians|America|Diseases)"
    r"(?:[ ](?:of|for|on)(?:[ ](?:the|and|&|[A-Z][\w'-]+)){1,5})?")

# -- makers and brands of devices, vaccines and instruments ----------------------------------------------------
# A maker is an employer too: only with a device or a vaccine beside it is it the maker (deid/proof.py).
MAKERS = frozenset("""
ventana dako abbott arthrex baxter bd biomet biosense biotronik covidien dexcom ethicon fitbit ge hologic insulet invacare leica linvatec livongo medtronic mitek
moderna novavax omron pfizer philips resmed respironics roche samsung siemens smith&nephew stryker synthes toshiba zimmer zoll
""".split())
PRODUCTS = frozenset("""
hemovac gore-tex goretex ethilon vicryl prolene monocryl nylon chromic solia eluna tendril medihoney silvadene iodosorb aquaphor eucerin hydrofera mepitel tubigrip dermagraft apligraf isodry biodex
accu-chek accucheck airsense aquacel bair boostrix coban comirnaty dermabond dreamstation dtap duoderm epipen ethibond flu fluarix flublok flumist
fluzone freestyle gardasil gelfoam glucometer havrix hepatitis hpv hugger infanrix influenza ipv kaletra kerlix kinrix libre lifevest menactra menveo
mepilex mmr monocryl mychart omnipaque omnipod oncotype optifoam optiray pcv13 pcv20 pds pediarix pentacel pneumovax polio ppsv23 prevnar prolene
proquad rotarix rotateq shingrix spikevax steri-strip steri-strips surgicel tdap tegaderm tendril theraband trumenba twinrix unna vanc vaqta varicella
varivax vicryl visipaque xeroform zostavax
""".split())
# Pharmacies are found by their name and replaced; a rule never takes one for a person ("call Walgreens at").
STORES = frozenset("cvs walgreens rite-aid caremark express-scripts".split())
BRANDS = MAKERS | PRODUCTS | STORES

# -- medicines by brand -----------------------------------------------------------------------------------------------
# Beyond `deid.taxonomy.CLINICAL_TERMS`: names a model takes for a person or a place. Generic names are known
# by their endings (`deid.taxonomy.drug_like`).
MEDICINES = frozenset("""
allopurinol metformin warfarin digoxin insulin prednisone prednisolone methylprednisolone dexamethasone hydrocortisone methotrexate hydroxychloroquine
sulfasalazine leflunomide colchicine aspirin acetaminophen ibuprofen naproxen ketorolac meloxicam celecoxib gabapentin pregabalin duloxetine tramadol
morphine hydromorphone oxycodone hydrocodone methadone buprenorphine naloxone furosemide torsemide bumetanide spironolactone hydrochlorothiazide
carbo pembro nivo ipi chlorthalidone clonidine hydralazine nitroglycerin amiodarone diltiazem verapamil heparin enoxaparin apixaban clopidogrel ticagrelor levothyroxine
liothyronine albuterol ipratropium tiotropium budesonide fluticasone montelukast ondansetron metoclopramide famotidine senna docusate lactulose
potassium magnesium calcium folate thiamine vancomycin cefazolin ceftriaxone cefepime piperacillin tazobactam meropenem amoxicillin clavulanate
doxycycline azithromycin clindamycin metronidazole trimethoprim sulfamethoxazole nitrofurantoin linezolid lithium lamotrigine levetiracetam valproate
carbamazepine topiramate quetiapine olanzapine aripiprazole haloperidol trazodone mirtazapine bupropion buspirone lorazepam clonazepam zolpidem
melatonin rocuronium succinylcholine sugammadex neostigmine glycopyrrolate epinephrine norepinephrine phenylephrine vasopressin lidocaine bupivacaine
ropivacaine oxytocin misoprostol cisplatin carboplatin paclitaxel docetaxel doxorubicin cyclophosphamide capecitabine oxaliplatin tamoxifen letrozole
anastrozole semaglutide tirzepatide empagliflozin sitagliptin glipizide glimepiride
ancef arimidex cytotec dilaudid femara herceptin k-dur lovenox neulasta norco pitocin rocephin taxol toradol zosyn
accupril aciphex actonel actos adempas adipex advate afinitor aggrenox ajovy albenza alecensa alimta alkeran aloxi altace amaryl amitiza amoxil anaprox
androgel anoro apidra aptiom aricept arimidex aristada armour arnuity aromasin asacol atacand atripla atrovent aubagio austedo avalide avandia avapro
avelox avodart azilect azor bactroban banzel baraclude basaglar belsomra benicar betapace betaseron bevespi biaxin biktarvy boostrix breo breztri brilinta
briviact bunavail bydureon byetta bystolic caduet calan caplyta carafate carbatrol cardizem cardura catapres cefzil celestone celontin chantix cimduo
cleocin climara clinoril clozaril combigan combivent complera concerta corlanor cosopt cotempla creon cresemba cubicin cutivate cyklokapron cytomel
daliresp dayvigo decadron demerol depakene descovy desyrel detrol dexilant diastat dificid dilantin doptelet dostinex dovato duavee duexis dulera
duoneb duragesic dyazide edarbi edurant efudex elidel eliquis emflaza emtriva entresto envarsus epclusa epidiolex epivir epogen erleada esbriet
estrace eucrisa evista exelon exforge fanapt farydak fasenra feldene femara fetzima fioricet firazyr flolan florinef focalin fortaz
fragmin frova fycompa gattex genvoya geodon gilenya gilotrif glucotrol glyxambi haldol harvoni hyzaar imbruvica imdur imfinzi inderal inlyta
inspra intelence intuniv invega invokana isentress isordil janumet jentadueto jublia juluca kadcyla kapvay kerendia kineret kombiglyze kyprolis
lamisil lanoxin latuda lenvima lescol leqembi letairis leukeran levemir levitra levophed lexiva librax librium linzess livalo lokelma lomotil lotensin
lotrel lovaza lucentis eylea lumigan lunesta lupron luvox lynparza lysteda mavenclad mavyret maxalt maxzide mektovi mestinon micardis minipress
mirapex mirena motegrity mounjaro movantik multaq myfortic myrbetriq namenda namzaric nardil nasonex natazia nesina neulasta neupogen
nexavar nexplanon niaspan norpace nplate nucala nucynta nuedexta nulojix nurtec nuvaring nuvigil ocaliva odefsey ofev olysio omnicef onfi onglyza
onpattro opana opsumit orilissa orkambi ortho-novum oxtellar pamelor paraplatin parnate patanol paxil pentasa perforomist phenergan phoslo plaquenil
pomalyst praluent precose prezista prinivil pristiq procardia procrit prograf prometrium promacta protopic provera provigil pulmicort qulipta
qvar ranexa rapaflo rapamune razadyne rebif relistor relpax remodulin renvela repatha requip rescriptor restasis restoril retacrit retin-a revatio
rexulti reyataz ridaura risperdal robaxin rocaltrol roxanol roxicodone rozerem rubraca rukobia rybelsus rytary sabril sancuso sandimmune sandostatin saphris
savaysa savella selzentry sensipar serevent signifor silenor simbrinza sinemet skelaxin skyla solu-medrol soma sovaldi spinraza sprycel stalevo starlix
steglatro stiolto stivarga strattera striverdi stribild subutex sustiva sutent symdeko symfi symproic synagis synjardy synribo tarceva tarka tasigna
tecfidera tegretol tekturna temodar tenormin teveten thalomid tikosyn timoptic tivicay tofranil toujeo tracleer tradjenta trandate travatan
trelegy tresiba trexall tribenzor tricor trikafta trileptal trintellix triumeq trizivir truvada tukysa tymlos tysabri ubrelvy uceris ultomiris
uniretic unithroid uptravi urocit-k uroxatral valcyte vascepa vasotec velcade velphoro veltassa vemlidy venofer verzenio vesicare vfend
viibryd vimovo vimpat viramune viread visken vistaril vivitrol voltaren vosevi votrient vraylar vytorin welchol xadago xalatan xalkori xarelto
xeloda xeomin xifaxan xigduo xofluza xopenex xyrem yaz yervoy zanaflex zantac zarontin zaroxolyn zebeta zejula zelapar zelboraf zemplar zenpep
zepatier zestoretic zetia ziac ziagen zinbryta ziextenzo zioptan zocor zofran zoladex zolinza zomig zonegran zontivity zortress zovirax zubsolv zykadia zyprexa
zytiga zyvox versed fentanyl ketamine propofol golytely moviprep suprep synvisc euflexxa orthovisc kenalog septocaine narcan
""".split())

# -- words of these lists that somebody or some place is called too ------------------------------------------------------
# None of them proves anything on its own (deid/proof.py): "Case", "Skyla", "Ada", "Lebanon". Eponyms are all
# surnames and have rules of their own (deid/eponyms.py).
# What is felt, seen and done, in small letters only: with a capital some of these are names.
FINDINGS = frozenset("""
abrasion abrasions abscess ache aches afebrile alert ambulatory ankle apnea ascites atrophy baseline belly benign bilateral bleed bleeding blister blisters blurry bowel bowels bradycardia breath breaths
brisk bruise bruised bruising bump burn burning callus chills chronic clammy clubbing cold congestion constipation contusion cool cough cramp cramps cramping crackles crusting cyanosis
dehydrated dehydration diaphoresis diaphoretic diarrhea dizziness dizzy drainage dry dull dysphagia dyspnea dysuria ecchymosis edema effusion elbow emesis epistaxis erythema exudate eye eyes
faint fair fatigue febrile fever firm fundus lochia boggy midline scant flank flushed foot gait gangrene good granulation groin guarding hand hands head headache headaches hearing heartburn hematemesis hematochezia hematoma
hematuria hemoptysis hives hoarse hot hyperemia incision incontinent induration infection inflamed injury intact intermittent irritated itching itchy jaundice joint joints knee
lac laceration lacerations lesion lesions lethargic limp limping living loose lump maceration mass melena mild moderate moist murmur nausea nauseated necrosis nosebleed numb numbness
orthopnea pain painful pale palpitations pallor plantar poor pressure productive pruritus purulent rales rash rebound red redness regular rhonchi rigid rough scab scar seizure seizures sensation serosanguinous
serosang severe sharp shoulder shoulders sinus skin slough slurred smooth sober soft sore soreness sores spasm spasms speech sputum stable steady stiff stiffness stool stools strain stridor stroke strong
supple swelling swollen syncope tachycardia tachypnea tender tenderness throbbing tight tingling tinnitus toe toes tremor tremors ulcer ulcers unsteady urine urticaria vertigo vomiting warm weak weakness weeping
wet wheeze wheezes wheezing wound wounds wrist
""".split())
NAMESAKES = frozenset("""
bill board bone brain call case center child comfort core day fall general hand head high home level long max min page post short ward sleep vital
ace ada aki alf ama ana asa cea ed eva gerd gu ha lad le lue mar min ros star tia ivy ira ian ida mia
allegra armour calan echo mirena norco skyla soma tarka yaz unna libre coban
brazil chad china cuba denmark egypt england france germany holland india ireland israel italy jordan kenya lebanon malta mexico monaco
norway palestine panama peru poland scotland spain sweden turkey wales
""".split())
