# ClinicSafeAI research notes (text extract)

Extracted with pdftotext from ClinicSafeAI_research_notes.pdf (45 pages). The 15 embedded images (UI mockups, diagrams) are not included; see the PDF. Content is reproduced as supplied and has not been edited or fact-checked here; see PROJECT_CONTEXT.md for verification status.

```text
                                           ClinicSafeAI

Background
Is it automatically HIPAA-compliant if I use OpenAI for Clinicians?
No. Using OpenAI for Clinicians does not automatically make your entire workflow HIPAA-compliant.
There is an important distinction between using a healthcare-oriented AI product and operating a
HIPAA-compliant system.

For physicians, the key question is not simply whether OpenAI supports HIPAA compliance. It is whether
the specific product, account, data-handling arrangement, and workflow are covered by the appropriate
HIPAA protections. I would be particularly careful before uploading identifiable patient records, clinical
notes, lab reports, or scanned documents.
1. What OpenAI actually provides
As of November 2, 2026, OpenAI explicitly lists ChatGPT for Clinicians as a HIPAA-eligible product.
The important details are:
Item                               OpenAI's position
HIPAA support                      Yes
Business Associate Agreement       Available
(BAA)
PHI permitted                      Yes, once the BAA is in place and the clinician is authoriz

Model training on submitted conteNo

Third-party GPTs and connected Require separate review and appropriate agreements
apps
Multiple physicians under one      Individual clinician BAA is not a substitute for an
organization                       organization-wide agreement

2. What physicians must do first
For an eligible individual physician:
Register for ChatGPT for Clinicians and complete clinician verification.
Open Settings → Agreements.
Review and sign the Business Associate Agreement.
Confirm that the BAA is active before submitting PHI.
Use only functionality covered by the BAA.
Review connected apps, custom GPTs, and other integrations separately.
OpenAI specifically says not to submit PHI before the BAA is in place.

3. Does signing the BAA make everything HIPAA-compliant?
No. This is particularly important if you're building a physician-facing application.
You still need to address:
Access control: Who can access patient information?
Encryption: Protect PHI in transit and at rest.
Audit trails: Track access, processing, and disclosures.
Data retention: Define how long patient information is stored.
Risk assessment: Identify and mitigate security risks.
Third-party services: Ensure vendors handling PHI have appropriate agreements.
Breach response: Establish procedures for security incidents.
OpenAI itself explicitly states that signing a BAA does not automatically make your application
HIPAA-compliant.




One additional distinction: removing obvious names and dates is not necessarily sufficient HIPAA
de-identification. The output must meet an accepted HIPAA de-identification method, such as Safe Harbor
or Expert Determination.

Official documentation:
ChatGPT for Clinicians – OpenAI
OpenAI HIPAA-eligible products and functionality
OpenAI BAA requirements

My thinking: For your physician-friendly Windows/Mac application, I would make local de-identification the
default, with a clearly separated optional workflow for physicians who have an authorized
HIPAA-compliant AI environment.

That gives physicians a much safer and simpler experience without making them understand the technical
details of PHI processing.

If I am a physician that is using the OpenAI for clinician and has submitted the BAA agreement, can I send
my patient data to open ai and let it remove the PHI data?

Yes, potentially. If you are a verified physician using ChatGPT for Clinicians and have an executed, active
Business Associate Agreement (BAA) with OpenAI, you may be permitted to upload identifiable patient
data and ask OpenAI to de-identify it.
However, three conditions are critical:
The BAA must cover the specific service and features you use. Signing a BAA for ChatGPT for
Clinicians does not automatically cover OpenAI's API, other ChatGPT products, custom integrations, or
third-party applications.
The PHI processing must be authorized. You must be using the service for a permitted purpose under
HIPAA, with your practice's required privacy and security safeguards.
The de-identification results must be validated. An LLM can miss identifiers, including information
embedded in free-text clinical notes. You cannot assume that asking it to "remove all PHI" produces
HIPAA-de-identified data.

The important distinction is that HIPAA can permit a business associate to receive PHI for the purpose of
de-identifying it, provided the arrangement and use are properly authorized. You do not necessarily have
to remove PHI before sending it to a covered business associate.

What this means in practice
Suppose you upload a patient note containing a name, date of birth, medical record number, diagnosis,
and treatment history. You can ask ChatGPT for Clinicians to identify and redact patient identifiers,
provided your use meets the BAA requirements.

For example:
De-identify this clinical note using the HIPAA Safe Harbor method. Remove the applicable identifiers,
including names, geographic details, dates, medical record numbers, and other identifying information.
Preserve clinically relevant information where possible. Flag any information that could still identify the
patient. Do not invent or change clinical facts.
However, the result still requires verification. Safe Harbor has specific requirements, including
removing all 18 categories of identifiers and having no actual knowledge that remaining information could
identify the individual.
One important distinction for your AI application
Scenario                                            Can you send PHI?
Physician manually uploads records to their verifiedYes, subject to authorization and covere
ChatGPT for Clinicians workspace with an active Bfunctionality

Physician uses an ordinary personal ChatGPT         Not under the Clinicians BAA
workspace
Your application sends records through the OpenA Only with separate applicable API BAA
API                                              coverage and required configuration

Your application uses third-party GPTs or connectoOnly after verifying their PHI permission
                                                  and agreements

OpenAI's current documentation confirms these distinctions.

My key recommendation: If you're building a de-identification application for multiple physicians, do not
rely on each physician's individual ChatGPT for Clinicians BAA to cover your application's backend.
Instead, evaluate a separate OpenAI API BAA and the required Modified Retention configuration.
One question that makes a significant architectural difference: Are you planning for physicians to upload
patient documents directly into ChatGPT for Clinicians, or to upload them into your own application, which
then calls OpenAI's API to remove PHI?

Under the HIPAA Privacy Rule, the Safe Harbor method of de-identification requires removing 18 specified
categories of identifiers relating to the patient or the patient's relatives, employers, or household members.
The governing federal regulation is 45 CFR § 164.514(b)(2).
Official government sources
45 CFR § 164.514 — Federal regulation (eCFR)
U.S. Department of Health and Human Services — Guidance Regarding Methods for De-identification of
PHI
The 18 HIPAA Safe Harbor identifiers
# Identifier category       What must be removed
1 Names                     Patient names and other names covered by the rule, including
                            first and last names
2   Geographic subdivisionsGeographic details smaller than a state, including street
                            addresses, cities, counties, precincts, and ZIP codes, subject to
                            the limited three-digit ZIP exception
3   Dates                   All elements of dates except year directly related to an individu
                            including birth, admission, discharge, and death dates; special
                            rules apply to ages over 89
4   Telephone numbers       Home, mobile, work, and other telephone numbers
5   Fax numbers             All fax numbers
6   Email addresses         Personal and professional email addresses
7   Social Security numbers Full or partial SSNs that identify an individual

8 Medical record numbers MRNs and other medical record identifiers

9 Health plan beneficiary Insurance member and beneficiary identification numbers
   numbers
10 Account numbers          Patient account and billing account numbers
11 Certificate/license numbeProfessional licenses, certificates, and other covered identifying
                            numbers
12 Vehicle identifiers      License plates, VINs, and vehicle serial numbers
13 Device identifiers       Medical device serial numbers and other device identifiers

14 Web URLs                  Web Universal Resource Locators (URLs) that are identifiers
                             under the rule
15 IP addresses              Internet Protocol addresses
16 Biometric identifiers     Fingerprints, voiceprints, and comparable biometric identifiers

17 Full-face photographs Full-face photographic images and comparable images
18 Other unique identifiers Any other unique identifying number, characteristic, or code,
                            except as permitted under § 164.514(c)

These categories are defined by federal regulation, not by OpenAI. A BAA does not change what
must be removed to meet Safe Harbor.
Important exceptions and clarifications
1. Dates and ages
A date such as 04/15/2025 generally must be reduced to 2025 when directly related to the individual. Ages
90 and above must be grouped as 90 or older, rather than retaining the exact age.
2. ZIP codes
The first three ZIP digits may be retained only when the corresponding geographic population exceeds
20,000 under the Census-based rule. Otherwise, they must be changed to 000.
3. Actual knowledge of re-identification
Even after removing the 18 categories, the covered entity must not have actual knowledge that the
remaining information could identify the individual, either alone or combined with other information.
For example, a clinical narrative identifying a patient as the only surviving recipient of a rare procedure at
a particular institution might remain identifying even after names and dates are removed.
HIPAA compliance checklist for a small practice
Before processing real patient records, I would require:

   1.​ Business Associate Agreement (BAA): If OpenMed or its hosting/provider processes PHI on
       behalf of the clinic, establish the appropriate BAA.
   2.​ Deployment review: Confirm whether the software runs locally, in the clinic's private cloud, or
       through an external API.
   3.​ No unauthorized external transmission: PHI must not be sent to an external model or logging
       service without the necessary contractual and HIPAA safeguards.
   4.​ Encryption: Protect PHI at rest and in transit.
   5.​ Access control: Role-based permissions, MFA and minimum-necessary access.
   6.​ Auditability: Log who accessed, processed, exported or modified patient data.
   7.​ Validation: Test against representative clinical notes, including difficult cases.
   8.​ De-identification certification: Have a qualified expert determine whether the intended dataset
       meets the appropriate HIPAA standard.

A BAA alone does not make a system compliant. The clinic also needs appropriate risk analysis,
policies, safeguards and vendor oversight.


Applying Safe Harbor to ChatGPT de-identification
For your clinical workflow, I recommend having the AI produce two separate outputs: a de-identified
clinical document and a review report identifying what was removed, what was generalized, and any
potential residual identifiers.
Importantly, AI-assisted redaction is not itself certification of HIPAA compliance. The final document must
satisfy the regulatory requirements.
The most useful primary source is the HHS Safe Harbor de-identification guidance, which explains the
regulation and provides practical examples.
Deidentification Rule
https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html?utm_source=chatg
pt.com
Designing Workflow

The recommendation is to design the workflow so that patient-identifiable information (PII/PHI) is
removed inside the clinic's controlled environment, before any data is sent to an external AI model.

This is particularly important for independent practices that may not have the IT security infrastructure
of a large hospital.
One important point: pseudonymizing data (replacing patient names with IDs) is not necessarily HIPAA
de-identification. The original patient identifiers and linkage table must remain protected.

Commonly Used Libraries

I would divide the de-identification process into four functions:


       Function                               What it should detect or do



 Structured data          Remove names, DOB, MRN, SSN, phone, email, address



 Unstructured data        Scan physician notes, referrals, PDFs, discharge summaries



 Contextual identifiers   Detect rare conditions, occupations, family details and unique
                          events



 Data protection          Maintain secure mappings, access controls and audit trails


For independent clinics, I would not rely on an LLM alone. I would use a hybrid architecture:
   ●​ GLiNER / GLiNER-PII: Detect entities in clinical text.
   ●​ Deterministic rules: Catch MRNs, phone numbers, email addresses, dates and other
      predictable identifiers.
   ●​ Structured-data scanning: Inspect database columns and Excel exports, not just narrative
      notes.
   ●​ Human review: Review uncertain detections and test for missed identifiers.
   ●​ Secure tokenization: Replace patient identifiers with random tokens when longitudinal
      analysis is needed. Keep the mapping separately within the clinic.

Build: Proposed technology stack

For a small independent rheumatology or radiology practice, I'd consider:


          Layer                                        Technology



 Data source                EHR exports, CSV, Excel, FHIR



 Local PHI detection        OpenMed + GLiNER



 Deterministic validation   Python rules and regex



 Secure storage             Encrypted local database



 Identity mapping           Separate encrypted token vault



 AI processing              Approved Azure AI environment or another BAA-supported
                            service



 Monitoring                 Access logs, audit reports, leakage testing


I would also make one architectural decision: never let the AI model that analyzes clinical data have
automatic access to the patient identity mapping.

One important HIPAA distinction: HHS recognizes two formal methods—Safe Harbor and Expert
Determination. An automated detection model does not itself establish that either standard has been
met.


   1.​ OpenMed

I found the OpenMed project at OpenMed: openmed.life.
Its published capabilities are particularly interesting for small practices:

      ●​   Local/on-device PHI detection and de-identification.
      ●​   50 PII entity types.
      ●​   Support for structured and unstructured text processing.
      ●​   Masking, redaction, hashing, replacement and date shifting.
      ●​   Python package and local service deployment.
      ●​   Audit reporting and configurable release gates.​


Potentially useful for independent clinics

Here is an example of how a clinic could use it:


  None‎
  from openmed import deidentify


  note = """
  Patient John Smith, DOB 03/15/1965,
  MRN 123456, has rheumatoid arthritis.
  """


  result = deidentify(
           note,
           method="mask",
           lang="en"
  )


  print(result.deidentified_text)


Illustrative output:


  None‎
  Patient [NAME], DOB [DATE],
  MRN [ID], has rheumatoid arthritis.


This is an illustration, not a guarantee that every identifier will be detected.

Important: OpenMed's published local-first design is promising, but I would not characterize the
software itself as HIPAA-certified or assume its output meets Safe Harbor. Those claims require
independent verification and an appropriate compliance process.


Questions I would ask before deployment
      1.​ Has its detection performance been independently benchmarked against real-world clinical
          notes?
      2.​ What are its false-negative rates for all 18 HIPAA Safe Harbor identifier categories?
      3.​ Does it detect identifiers in tables, scanned PDFs, OCR output and free-text notes?
   4.​ Can it run entirely offline, including model downloads and updates?
   5.​ Does its audit report contain any original PHI?
   6.​ How does it handle rare diagnoses and contextual identifiers that could indirectly identify a
       patient?
   7.​ How does it validate the final output against Safe Harbor or Expert Determination?

The last question is particularly important. Removing names and MRNs does not necessarily remove
all re-identification risks.

My recommendation

I would pilot with one independent clinic before committing to a broader architecture.

Start with synthetic data, then conduct an authorized validation using representative clinical records
inside the clinic's controlled environment. Have a qualified privacy expert assess the resulting dataset.

There is a potentially valuable business opportunity here: independent physicians need affordable,
practical AI infrastructure without having to build an entire hospital-grade IT department.

Given your interest in building AI solutions for physician practices, I would approach this as a reusable
small-practice PHI protection and AI enablement layer, rather than simply a document-redaction tool.
3. ChatGPT and Claude: two possible destinations

This is an important distinction for your architecture.


         AI service                                       Approach



 ChatGPT consumer             Use only appropriately de-identified information
 account



 OpenAI API                   A BAA and eligible configuration are available for qualifying
                              organizations



 Claude Free/Pro/Max          Use only appropriately de-identified information



 Anthropic API                BAA may be available for eligible services and configurations


OpenAI requires an executed BAA and the applicable modified-retention configuration for covered API
use of PHI.

OpenAI Help Center+1

Anthropic offers BAAs for qualifying HIPAA-eligible commercial services, subject to configuration and
feature restrictions. Its consumer Claude subscriptions are not covered by that BAA.

Claude Help Center+1
My preference: Initially, process only properly de-identified records through the AI assistant. This
reduces the number of vendors, contracts and compliance dependencies involved in the pilot.

If a record cannot be adequately de-identified while preserving the clinical information needed, use a
separately approved HIPAA-compliant AI pathway rather than weakening the de-identification
requirements.


4. How I would build the first MVP
I would keep the initial product deliberately simple.




I would build it in five phases:

    1.​ Document ingestion: PDF, DOCX, TXT and copy/paste.
    2.​ Local processing: OpenMed, supplemented with deterministic rules and OCR.
    3.​ Review interface: Highlight detected PHI and allow physician corrections.
    4.​ Release gate: Apply documented Safe Harbor or Expert Determination criteria.
    5.​ AI integration: Connect to ChatGPT or Claude through approved APIs.

For the first pilot, I would avoid direct EHR integration. Start with document uploads and synthetic
records, then move to authorized real-world testing.

5. Useful resources

    ●​   OpenMed: Technical documentation
    ●​   HHS: Official HIPAA de-identification guidance
    ●​   OpenAI: API BAA requirements
    ●​   Anthropic: Claude BAA requirements
Then I would focus on building a PHI de-identification gateway between an independent physician's
EHR and ChatGPT/Claude.

The objective is straightforward:

A physician should be able to take a clinical note, referral, lab report, or patient history, have identifiers
removed securely, and then use an AI assistant to help with clinical reasoning, summarization,
literature review, or documentation support—without unnecessarily exposing patient identities.

I would design this as a small, easy-to-use application rather than asking physicians to learn Python or
operate a complicated security platform.


6. One additional recommendation
Don't assume that OpenMed's ability to detect 50 PII entity types means it catches every HIPAA
identifier. Its published project documentation is promising, but you should independently test its
false-negative rates, OCR performance, clinical context handling and release-gate behavior.

local-first clinical AI+1

For this particular application, I would measure:

    ●​   Identifier detection recall (especially false negatives).
    ●​   Clinical information preservation.
    ●​   Time required per document.
    ●​   Percentage of documents requiring human intervention.
    ●​   Whether any original PHI appears in logs, errors or outbound requests.

I see an opportunity to make this a practical AI adoption product for independent physicians: a secure
document-processing layer that lets doctors use their preferred AI tools without having to become
cybersecurity or AI infrastructure experts.

The first thing I'd like to establish is:

Are the physicians primarily using ChatGPT and Claude through their regular web interfaces today, or
are they willing to use a dedicated application that connects to those models through APIs?

That decision will determine how I would build the integration, user experience and security
architecture.

would not give physicians OpenMed itself as the product. I would use OpenMed as the underlying
engine and package it into an installable desktop application.

Think of it as a small, private PHI Protection Assistant that physicians install once and use with one or
two clicks.

The physician shouldn't need to know what Python, GLiNER, APIs, models, or de-identification
algorithms are.

1. What I would deliver to the physician

Recommended product direction

A Windows and Mac desktop application
The physician's experience:

   1.​ Open the application.
   2.​ Drag a document into it.
   3.​ Click De-identify.
   4.​ Review highlighted identifiers.
   5.​ Click Approve.
   6.​ Copy or send the approved text to their authorized AI assistant.

No command line. No API configuration. No technical setup by the physician.

2. What technology would I use?

I would separate the product into three layers.


     Component                        Recommended approach



 Desktop application     Tauri or Electron



 PHI detection engine    OpenMed + GLiNER + deterministic rules



 Document                Python backend running locally
 processing
 OCR                        Local OCR engine



 Security                   Encrypted local storage, access controls, audit logs



 Distribution               Signed Windows installer and notarized Mac installer



Why not simply install OpenMed?
OpenMed currently provides a Python package, local service and command-line workflows. Its
documentation describes installation and local processing, but that is not the same as a polished,
physician-friendly desktop application.

local-first clinical AI+2

I would build the user interface around it.

3. Three deployment options




4. One security feature I would insist on

Do not just remove identifiers. Build a release-control mechanism.

For example:

    ●​ Original document stays in its original local location.
     ●​   Processing occurs locally.
     ●​   Temporary files are encrypted and deleted according to a defined retention policy.
     ●​   No PHI in application logs or crash reports.
     ●​   No automatic cloud uploads.
     ●​   Outbound network connections are restricted to approved destinations.
     ●​   The physician must approve the de-identified output.
     ●​   A qualified privacy expert validates the de-identification methodology.

Also, preserve clinically important information where possible. Removing dates, ages, geographic
information or rare clinical details indiscriminately can make an otherwise useful clinical record
unusable.

HIPAA's two de-identification methods remain the governing standard, not the software's confidence
score.

HHS.gov



5. How I would approach building this
I would build a pilot for 3–5 independent physicians:


 Phas                         Deliverable
  e



 1          Windows/Mac installable prototype



 2          OpenMed integration and document
            processing



 3          PHI review and approval interface



 4          Security testing and clinical validation



 5          Controlled pilot with physicians


I would use synthetic data first and only move to real patient information after the security, privacy and
validation requirements are satisfied.


6. Two decisions before designing the actual product
1. What computers do the physicians use?

Windows only
Mac only
Both Windows and Mac

2. How should they use the de-identified output?

Copy and paste into ChatGPT or Claude
Direct connection to ChatGPT and Claude APIs
Both

3. What documents should the first version support?

PDF, Word, and copy/paste
PDF, Word, Excel, and copy/paste
All of the above plus scanned documents
Submit choices

My goal would be to make this something a physician can install in five minutes, understand in five
minutes, and use without calling an IT person every time.

That is the product—not OpenMed's Python package.


Technical architecture and MVP plan: Physician PHI Protection Assistant

Based on your choices, I would build a cross-platform, installable desktop application for Windows and
Mac, designed specifically for physicians in independent practices.

The guiding principle is:

The physician installs one application, drops in a document, clicks a button, reviews the de-identified
result, and copies it into ChatGPT or Claude.

No coding, API keys, model configuration, or cloud infrastructure management by the physician.

I would treat this as a product that could eventually be distributed to multiple independent practices,
not just a one-off tool for a single clinic.


Recommended architecture
Local-first desktop application with a Python processing engine and a secure, human-reviewed release
process.
1. Proposed product architecture

Physician desktop application

Windows installer · macOS installer

Layer 1 — User interface

Document upload and drag/drop

Document preview and OCR

PHI highlighting and correction

Approval and copy to clipboard
Layer 2 — Local processing engine

   ●​    OpenMed integration
   ●​    GLiNER / GLiNER-PII entity detection
   ●​    Deterministic identifier detection
   ●​    OCR for scanned documents
   ●​    Structured data processing
   ●​    Contextual identifier detection

Layer 3 — Privacy and release controls

   ●​    HIPAA de-identification workflow
   ●​    Human review
   ●​    Quality checks
   ●​    Local audit trail
   ●​    Temporary file cleanup
   ●​    Export restrictions

Layer 4 — Physician's AI destination

ChatGPT

Manual paste

Claude

Manual paste
No automatic PHI transmission

One important design decision: the application should not need a cloud account to perform its core
de-identification function. Model downloads, software updates and optional licensing can use the
internet, but patient documents should remain local throughout processing.

2. Recommended technology stack

I would choose the following stack rather than build everything from scratch.


         Layer                    Technology                             Reason



 Desktop shell          Tauri 2                          Windows and macOS installers



 Interface              React + TypeScript               Friendly, modern interface



 Backend                Python                           AI and document-processing
                                                         ecosystem
 PHI engine             OpenMed                            Clinical entity detection and redaction



 Secondary              GLiNER / deterministic rules       Additional identifier coverage
 detection



 OCR                    Tesseract or PaddleOCR             Local scanned-document processing



 PDF processing         PyMuPDF                            Text extraction and PDF redaction



 Word / Excel           python-docx / openpyxl             Document and spreadsheet
                                                           processing



 Local database         SQLite                             Settings and non-PHI audit records



 Security               OS keychain / Windows DPAPI Protect local encryption keys



Why Tauri rather than Electron?
Tauri uses a Rust application layer and a web-based interface. It is a good fit for a relatively lightweight
desktop application that does not need a full browser runtime.

I would use Python as a bundled local processing engine. The physician sees only the desktop
application.

One technical caveat: OpenMed's core supports local inference, but its document ingestion capabilities
vary by format and release. Its documentation describes OCR and document-processing adapters,
while some PDF and DOCX paths require separate conversion. I would build our own consistent
document-ingestion layer rather than depend on a single OpenMed document handler.

GitHub+2
3. Document-processing architecture

This is where I would spend considerable engineering effort. Different document formats hide
identifiers in different places.


     Input                                         Processing



 PDF              Extract text, inspect metadata, inspect annotations and attachments
 Scanned           Render pages locally, OCR, map detections back to page coordinates
 PDF



 Word              Extract paragraphs, tables, headers, footers, comments and tracked
                   changes



 Excel             Inspect all sheets, hidden rows/columns, cell values, comments and
                   metadata



 Images            Local OCR, metadata inspection and image redaction



 Copy/paste        Text extraction and PHI detection


I would use a common intermediate representation so that every document type follows the same
privacy pipeline.

Document ingestion pipeline

PDF · DOCX · XLSX · Images · Text
Format-specific extraction and local OCR
Unified document representation
PHI detection and policy-based redaction
Validation and human review
Sanitized export and copy

Important implementation detail: For PDFs, the application must permanently remove the original text
beneath redactions, not simply draw black rectangles over it. The same principle applies to document
metadata, embedded files, hidden content and scanned-image regions.


4. Security architecture
I would make these non-negotiable requirements.


  Security control                             Implementation



 Processing              Local only



 Internet access         Disabled during document processing
 Model weights         Download once, verify integrity, pin versions



 Original documents    Never overwrite



 Temporary files       Encrypted where persisted, securely cleaned up



 Audit logs            Record actions and counts, never PHI values



 Local storage         Minimal retention



 Credentials           OS secure credential store



 Application updates   Signed packages and verified updates



 Clipboard             User-triggered copy, warning about clipboard history and
                       sync


I would also keep the Python backend bound to a private local interface, or communicate with it
through a protected process channel. It must not become a network service accessible to other
computers.

One subtle issue: Windows clipboard history and cloud clipboard synchronization can expose copied
content outside the application. The app should explain this and provide a safer workflow.

No document content, OCR output, detected identifiers or patient names should go to application
analytics, telemetry or crash reporting.

5. What should the physician actually see?

I would keep the interface extremely simple.


ClinicSafe
Private Clinical Document Assistant
Protected mode

Welcome! What would you like to do?

Drag your clinical documents here

PDF · Word · Excel · Scanned documents · Images
Processed on this computer

Processing options

Detect patient identifiers

On

Detect contextual identifiers

On

Preserve clinical meaning

On
De-identify document

Document status

Document scanned

Complete

Identifiers detected

12

Review required

2

Final review

Detected identifiers are highlighted for review. No output can be released until all required checks are
complete.

Awaiting physician approval
Illustrative product mockup; counts and status are examples, not actual processing results.

I would include three main screens:

     1.​ Upload and process.
     2.​ Review highlighted identifiers side by side with the original.
     3.​ Copy approved output.

No complicated settings on the home screen.

6. De-identification logic: the most important part

I would not make OpenMed's confidence score the final release decision.

Instead, use a layered detection approach.


       Detection layer                                 Example
 Pattern detection           Phone, email, SSN, MRN



 Named entity recognition    Patient and family names



 Clinical context            "Her husband John works at..."



 Geographic detection        Street address, city, ZIP



 Temporal detection          DOB, admission date, discharge date



 Indirect identification     Rare occupations, unique events, unusual
                             combinations


For a clinical note, the application should preserve important clinical content such as:

   ●​   Diagnoses and disease severity.
   ●​   Medication names and dosages.
   ●​   Lab results and measurements.
   ●​   Relevant medical history.
   ●​   Treatment response.
   ●​   Clinical reasoning.

Dates and ages require special attention. Safe Harbor has specific rules for dates and ages over 89. A
physician should not simply decide that a document is safe because the patient's name has been
removed.

Two possible de-identification policies

   ●​ Safe Harbor: Apply all 18 identifier removal requirements and ensure there is no actual
      knowledge that remaining information could identify the patient.
   ●​ Expert Determination: Use a qualified expert to determine that the risk of identification is very
      small and document the methodology and results.

HHS explicitly recognizes these two methods.

HHS.gov

For the initial product, I would have a qualified privacy expert define and validate the Safe
Harbor-oriented policy. I would not market the software as HIPAA-certified.

7. MVP implementation roadmap

I would plan an approximately 10–12 week development program, assuming a small experienced
engineering team and no major EHR integration.
12-week development roadmap

    1.​ Weeks 1–2: Foundation
          ○​ Confirm OpenMed version, license and model dependencies.
          ○​ Establish PHI detection benchmarks.
          ○​ Build Python processing engine.
          ○​ Establish threat model and privacy requirements.
    2.​ Weeks 3–4: Document ingestion
          ○​ PDF and scanned PDF.
          ○​ Word and Excel.
          ○​ Image OCR.
          ○​ Copy/paste.
          ○​ Metadata and hidden-content inspection.
    3.​ Weeks 5–6: De-identification engine
          ○​ OpenMed integration.
          ○​ GLiNER and deterministic rules.
          ○​ Identifier classification.
          ○​ Redaction and clinical-content preservation.
    4.​ Weeks 7–8: Physician interface
          ○​ Drag-and-drop interface.
          ○​ Side-by-side document review.
          ○​ Highlight and correct identifiers.
          ○​ Approval and clipboard export.
    5.​ Weeks 9–10: Security and testing
          ○​ Offline processing verification.
          ○​ Audit and temporary-file controls.
          ○​ Test false negatives and OCR quality.
          ○​ External security and privacy review.
    6.​ Weeks 11–12: Packaging and pilot
          ○​ Windows installer.
          ○​ Mac installer.
          ○​ Signed application packages.
          ○​ Installation documentation.
          ○​ Pilot with 3–5 physicians using authorized data.

What I would test before allowing real patient data

Use a carefully designed synthetic test corpus, followed by authorized clinical validation.

Measure:

    ●​   Identifier-level recall, especially false negatives.
    ●​   OCR errors and missed identifiers.
    ●​   Clinical meaning preservation.
    ●​   Hidden metadata and embedded-content leakage.
    ●​   Performance on long documents.
    ●​   Whether any patient data leaves the device.
    ●​   Whether a physician can complete the workflow without technical assistance.

I would make the release gate fail closed: if the document has an unsupported format, poor OCR
quality, unreviewed detection, or a validation failure, it cannot be labeled ready for AI use.

8. Distribution and installation
I would deliver two separate installers:




I would package the model weights with the installer or use a verified first-run download. For a true
offline installation, bundle the weights and all dependencies.

Updates should be signed, tested and controlled. The app should never silently download an
unverified model.

9. A note on ChatGPT and Claude

Your chosen copy-and-paste workflow is useful because it avoids building and maintaining two API
integrations.

However, there is an important distinction:

   ●​ Properly HIPAA-de-identified information is no longer PHI under the HIPAA de-identification
      standard.
   ●​ Unreviewed or incompletely de-identified records must not be sent to ordinary consumer AI
      accounts.
   ●​ If a practice wants to process PHI directly through AI, it needs an appropriately contracted and
      configured HIPAA-eligible service.

OpenAI and Anthropic have different eligible-service and BAA requirements, so these must be
checked before expanding the product to direct PHI processing.

OpenAI Help Center+3
10. What I would build first—and what I would postpone


          Build in MVP                        Postpone



 Windows and Mac app               EHR integration
 Local OpenMed processing          Automatic AI API connections



 PDF, Word, Excel, image OCR       Multi-clinic cloud administration



 PHI detection and review          Automatic re-identification



 Human-approved export             Automated clinical decisions



 Local audit trail                 Enterprise analytics dashboard


This keeps the first version achievable and reduces the compliance surface area.

11. My recommendation for your development strategy

I would use a modular architecture:

   ●​   Tauri + React for the desktop experience.
   ●​   Python for document processing and de-identification.
   ●​   OpenMed as an underlying engine, not the entire product.
   ●​   A separate validation layer that can be independently tested.
   ●​   A reusable packaging pipeline for Windows and Mac.

One consideration: OpenMed's source is published under Apache 2.0, but individual models and
datasets may have separate licensing conditions. Review those before redistributing model weights
inside a commercial installer.

GitHub+1

Three useful project resources

   ●​ OpenMed source repository
   ●​ Tauri desktop framework
   ●​ HHS de-identification requirements

12. One strategic decision: Build it as a reusable product

I would not build this exclusively for one physician.

I would design it as a product that can be installed by:

   ●​   Independent rheumatology practices.
   ●​   Radiology groups.
   ●​   Primary care clinics.
   ●​   Cardiology practices.
   ●​   Other small specialty practices.
The core engine remains the same. Later, you can add specialty-specific dictionaries and detection
rules without rebuilding the application.




What I would do next

I would create a development specification containing:

   1.​ Complete system architecture.
   2.​ GitHub repository and folder structure.
   3.​ Python backend API contracts.
   4.​ OpenMed integration and fallback detection logic.
   5.​ React screen designs.
   6.​ Security and HIPAA validation checklist.
   7.​ Windows/Mac build and packaging instructions.
   8.​ Synthetic clinical test dataset and acceptance criteria.

My advice: Build the first prototype around synthetic rheumatology and radiology records. Those give
you realistic clinical language, medications, lab results, imaging reports and patient identifiers to test
against. Then invite a few physicians to evaluate usability before moving into authorized real-world
validation.

That gives you a tangible product to demonstrate to independent practices, rather than just an AI
architecture proposal.

Is this type of product available on the market?



Yes. There are products in this market, but I see an important distinction between existing enterprise
de-identification platforms and the physician-friendly desktop application we have been discussing.

The market already has sophisticated PHI detection and de-identification technology. However, a
packaged, cross-platform application that an independent physician can install, use locally, review, and
then copy into ChatGPT or Claude is a more specific product proposition.

I would investigate the following competitors before investing in development.
2. How does the market compare with your proposed product?

Here is my assessment based on publicly advertised capabilities, not independent product testing.
           Capability                  Piixie         SecureHealth AI         Your concept



 Windows + Mac                   Yes,              Yes                       Yes
                                 advertised



 Local processing                Yes               Yes                       Yes



 Clinical PHI detection          Advertised        Yes                       Yes



 PDF and OCR                     Yes               Yes                       Yes



 Word and Excel                  Yes,              Not demonstrated          Yes
                                 advertised



 Human review                    Yes               Yes                       Yes



 ChatGPT/Claude workflow         LLM proxy         Copy/export or local AI   Copy/paste



 Physician-focused simplicity    To test           Practice-oriented         Core design
                                                                             goal


Sources:

The Local AI-Powered Data Anonymizer+2
3. Where I see a potential market opportunity

I would not compete on simply building another PHI detection engine.

OpenMed and other open-source technologies already provide much of the underlying capability.

I would compete on three things:

A. Physician experience

A physician should not need to understand de-identification policies, configure AI models, or manage
technical dependencies.

B. Clinical accuracy

Generic PII detection and clinical PHI detection are not identical.
For example, a system should recognize that:

   ●​   A patient's name in a physician's narrative is PHI.
   ●​   A medication name is clinical information, not an identifier.
   ●​   A rare disease combined with a specific location and date could create re-identification risk.
   ●​   A medical record number embedded in a scanned referral must be detected.

C. A safe bridge to existing AI tools

This is the product's most interesting positioning:




This is a potentially useful positioning, but it is not an uncontested market gap. Piixie already
advertises a very similar local anonymization-to-public-LLM workflow.

4. What I would do before spending money on development

I would actually download and test Piixie and SecureHealth AI first.

Here is a practical evaluation:


                 Test                                  Why it matters



 Upload a 20-page clinical note        Test realistic document processing



 Upload a scanned referral             Test OCR and identifier detection



 Upload a complex Word                 Test tables, headers and footers
 document



 Upload an Excel patient list          Test structured data
 Test rare clinical conditions           Evaluate contextual identification risks



 Inspect the exported document           Check hidden text and metadata



 Disconnect the internet                 Verify local processing



 Test physician usability                See whether nontechnical users can operate
                                         it


Use synthetic records initially. Do not upload real patient data into a vendor's browser demo.

Also ask each vendor for its security architecture, model provenance, independent detection
benchmarks, vulnerability testing, update process, and evidence supporting its HIPAA claims.

Important: Local processing reduces transmission risk, but it does not automatically establish HIPAA
compliance or guarantee successful de-identification.


5. My business recommendation
I would pause the 10–12 week development plan until you have completed this competitive
evaluation.

There are three possible strategies:

    1.​ Buy: Use an existing product if it passes your clinical and security tests.
    2.​ Partner: Use an existing de-identification engine and build a simpler physician-specific
        interface.
    3.​ Build: Develop a differentiated product if existing solutions fail important usability, clinical
        accuracy or deployment requirements.

My instinct is to investigate Option 2 first.

You could potentially save substantial development effort by using existing technology and
concentrating on physician usability, clinical validation and deployment.

One particularly important question for your business model:

Are you envisioning this as:

    ●​ A product that individual physicians purchase and install themselves?
    ●​ A subscription sold to independent clinics, with multiple physician accounts?
    ●​ A tool bundled into a larger AI adoption offering for physician practices?

That distinction will materially affect the architecture, pricing and competitive strategy.



Build: Implementation Plan: Physician-Friendly PHI De-identification Application
Recommended architecture: Local-first, AI-optional

I recommend building a cross-platform desktop application for Windows and macOS that allows
physicians to de-identify patient records without transmitting protected health information (PHI) to the
cloud by default.

The application should support clinical notes, PDF documents, Word files, spreadsheets, and
eventually scanned records and medical images.

The guiding principle is:

PHI stays on the physician's computer unless an explicitly authorized, HIPAA-eligible workflow is
enabled.

1. Proposed architecture

Windows / macOS Desktop Application

Physician-friendly interface • Local settings • No cloud account required

Local Processing Pipeline

1. Ingestion

PDF, DOCX, TXT, CSV

2. Extraction

Text, tables, OCR

3. Detection

Rules + NER + context

4. De-identification

Redaction or pseudonyms

5. Validation

Second-pass PHI checks

6. Review

Physician approval

Local-only

Save, export, audit

Default

Optional AI

Approved API + BAA + explicit authorization

Opt-in only
This architecture separates the desktop experience from the de-identification engine, making it easier
to test, maintain, and eventually deploy in clinical organizations.

2. Recommended technology stack

Because you already work with Python, clinical NLP, and local LLMs, I would retain Python as the core
engine rather than rewrite the application in JavaScript.


        Layer           Recommended technology                          Purpose



 Desktop UI            PySide6 / Qt                      Native Windows and Mac interface



 Application engine    Python 3.12+                      Orchestrates processing



 Document              PyMuPDF, python-docx,             Read PDF, Word, Excel
 extraction            openpyxl



 OCR                   Tesseract / PaddleOCR             Extract text from scans



 PHI rules             Microsoft Presidio                Pattern detection and anonymization



 Clinical NER          GLiNER2, GLiNER-PII               Contextual entity detection



 Medical               OpenMed (evaluate),               Clinical context and terminology
 terminology           medSpaCy



 Local AI              Ollama or ONNX Runtime            Optional local model inference



 Secure storage        SQLCipher, OS keychain            Protect settings and sensitive
                                                         mappings



 Cloud AI              OpenAI API or Azure OpenAI        Optional, explicitly authorized
                                                         processing



 Packaging             PyInstaller / Nuitka              Windows and macOS installers
Important: OpenMed should initially be treated as an evaluation dependency. Its precise package,
license, maintained functionality, and compatibility need verification before it becomes part of the
production architecture. Medical terminology recognition alone does not establish reliable PHI
detection.

I would also avoid making Ollama mandatory. A physician's laptop may have limited memory, and a
hybrid rules-plus-small-NER approach could be much faster.

3. Step-by-step implementation roadmap

Illustrative roadmap

16 weeks to a pilot candidate

Weeks 1–2

Scope, risk model, clinical requirements

Weeks 3–4

Desktop shell and document extraction

Weeks 5–7

PHI detection and transformation engine

Weeks 8–9

Validation and physician review

Weeks 10–11

Security, packaging, testing

Weeks 12–13

Optional HIPAA-eligible AI integration

Weeks 14–16

Clinical pilot and remediation

Planning estimates, not validated delivery commitments. OCR quality, security review, and clinical
validation may extend the schedule.

Phase 1 — Define the product and compliance boundaries

Weeks 1–2

Decide what the application is allowed to do before selecting more libraries.

   ●​ Define initial users: independent physicians, small practices, and clinical researchers.
   ●​ Start with English-language text documents.
   ●​ Choose HIPAA Safe Harbor as the initial ruleset; support Expert Determination later with
      qualified expert involvement.
   ●​ Document supported files, PHI categories, export policies, and prohibited operations.
    ●​ Conduct a security risk assessment and document the PHI data lifecycle.
    ●​ Establish responsibilities for the software vendor, physician, practice, and any cloud provider.

The HHS guidance recognizes two de-identification methods: Safe Harbor and Expert Determination.
Neither is satisfied merely by running an AI detector.

HHS.gov

Deliverable: Product requirements, threat model, PHI taxonomy, and compliance control matrix.

Phase 2 — Build the local desktop application

Weeks 3–4

Create the physician-facing experience.

Clinical De-ID

Local-only

Drop patient documents here

PDF · DOCX · TXT · CSV · XLSX

Plan upload module

Processing mode

On-device

No cloud connection required

Physician review before export

Conceptual UI, not a functioning application.

Implement ingestion adapters for each supported format. For PDF, inspect both visible text and
embedded objects. For Word and Excel, inspect comments, headers, hidden content, and metadata.

Deliverable: A working offline desktop shell that can open and preview synthetic clinical documents.

Phase 3 — Build the multi-layer PHI detection engine

Weeks 5–7

Use complementary methods rather than relying on one LLM.

Extracted clinical text

Rules

Presidio + regex

MRNs, SSNs, dates, phone numbers

Clinical NER
GLiNER2 / PII

Names, locations, contextual identifiers

Terminology

medSpaCy / OpenMed

Distinguish clinical concepts from identifiers

Entity reconciliation

Merge overlapping spans, normalize offsets, resolve conflicts

Policy-driven transformation

Remove, generalize, or replace identifiers

Use a common detection schema such as:

entity_type, start, end, source, confidence, proposed_action

For example:

Synthetic example

Original: "Mary Johnson, DOB 03/12/1975, visited the clinic on 04/20/2025 for rheumatoid arthritis."

De-identified: "[PATIENT], DOB [REDACTED], visited the clinic in 2025 for rheumatoid arthritis."

For strict Safe Harbor processing, preserve year-only dates where appropriate, and ensure contextual
identifiers are addressed. Preserve medical concepts such as rheumatoid arthritis, medications, and
laboratory results unless they create a separate identification risk.

Deliverable: A modular, locally executable de-identification engine with automated tests.

Phase 4 — Validate and enable physician review

Weeks 8–9

The greatest product risk is false negatives: PHI that remains undetected.

Create a review screen with the original document on the left and proposed de-identified version on
the right.

Use different highlighting for names, dates, identifiers, and uncertain detections. Let physicians
approve, remove, or add redactions.

Build a second-pass scanner that independently examines the output and blocks export for unresolved
critical findings.

Measure:


        Metric                             Why it matters
 PHI recall              How many true identifiers were detected



 PHI precision           How many flagged items were correct



 Residual PHI            Identifiers remaining after processing



 Clinical preservation   Whether clinically useful information survives



 Processing latency      Time per document and page



 Review burden           Corrections and time required per document


Set acceptance thresholds with clinical and privacy experts before the pilot. Do not equate a high
model confidence score with a HIPAA determination.

Deliverable: Reviewed de-identification workflow and a reproducible validation report.

Phase 5 — Security hardening and desktop packaging

Weeks 10–11

This phase is essential because local processing does not automatically mean secure processing.

Implement these controls:

   ●​ Encryption: Use operating-system encryption, protected application storage, and encrypted
      sensitive mappings.
   ●​ No telemetry containing PHI: Disable PHI-bearing analytics, error reporting, crash dumps, and
      debugging logs.
   ●​ No network access by default: Block document uploads and model downloads during
      processing.
   ●​ Secure temporary files: Avoid writing plaintext PHI to disk where possible; control caches, OCR
      outputs, and temporary storage.
   ●​ Redaction integrity: Permanently remove content rather than merely placing black rectangles
      over visible text.
   ●​ Secure updates: Digitally sign Windows installers and macOS applications; notarize macOS
      releases.
   ●​ Local audit records: Record processing events and software versions without retaining patient
      identifiers or document contents.

Also test what happens when the application crashes, loses power, or encounters an unsupported file.

Deliverable: Signed Windows and macOS test installers, security assessment, and deployment guide.
Phase 6 — Add optional HIPAA-eligible AI integration

Weeks 12–13

I would design two distinct integration modes.


      Mode              Data sent to AI                         Requirements



 De-identified AI   Only reviewed,            Confirm de-identification and permitted
 assistance         verified de-identified    downstream use
                    content



 Authorized PHI     Minimum necessary         Appropriate BAA, eligible API service, approved
 processing         PHI                       configuration, access controls, and organizational
                                              authorization


An important OpenAI distinction: a physician's ChatGPT for Clinicians BAA does not automatically
cover a separately developed application using the OpenAI API.

For OpenAI API processing of PHI, OpenAI currently requires an executed API BAA and Modified
Retention provisioning unless otherwise specified. Only eligible endpoints and configurations qualify.

OpenAI Help Center+1

I would implement a cloud-access gateway with a default-deny policy. The gateway should verify
authorization, eligible service configuration, minimum-necessary data, and an explicit user action
before transmitting anything.

Keep API credentials out of distributed desktop applications. Use an organization-controlled credential
broker or securely managed backend for PHI-capable integrations, with appropriate agreements for
every service handling PHI.

Deliverable: An independently configurable cloud module that can be completely disabled without
affecting local processing.

Phase 7 — Clinical pilot and release readiness

Weeks 14–16

Start with synthetic records and appropriately authorized test data. Include difficult cases such as
handwritten notes, scanned PDFs, uncommon names, physician names, dates embedded in
narratives, and unusual identifying characteristics.

Recruit a small group of physicians to evaluate accuracy, usability, and processing speed.

Before using real PHI in production, complete the relevant organizational security review, legal review,
clinical validation, and operating procedures. A successful pilot does not itself certify HIPAA
compliance.
Deliverable: Pilot evaluation, documented limitations, remediation plan, and production go/no-go
decision.

4. MVP scope: What I would build first

Implementation checklist

0 of 12 completed

First release

Offline Windows/Mac desktop interface

PDF, DOCX, TXT document processing

Presidio + GLiNER detection

HIPAA Safe Harbor rules engine

Physician review and export

Second-pass validation and local audit

Second release

OCR for scanned documents

CSV and XLSX processing

Optional local LLM

HIPAA-eligible cloud AI

Future expansion

DICOM and medical imaging

EHR/FHIR integrations

5. Suggested code architecture

  None‎

  clinical-deid/

  ├── desktop/

  │       ├── main.py

  │       ├── upload_view.py

  │       ├── review_view.py

  │       └── settings_view.py
├── core/

│   ├── ingestion/

│   │   ├── pdf.py

│   │   ├── docx.py

│   │   └── ocr.py

│   ├── detection/

│   │   ├── presidio_engine.py

│   │   ├── gliner_engine.py

│   │   ├── clinical_context.py

│   │   └── entity_merger.py

│   ├── deidentification/

│   │   ├── safe_harbor.py

│   │   ├── redaction.py

│   │   └── validation.py

│   └── security/

│       ├── encryption.py

│       ├── audit.py

│       └── network_policy.py

├── integrations/

│   ├── local_llm.py

│   ├── openai_gateway.py

│   └── azure_gateway.py

├── tests/

│   ├── synthetic_records/

│   ├── detection_tests/
  │       └── security_tests/

  └── packaging/

         ├── windows/

         └── macos/


The detection engines should expose a common interface so you can replace or upgrade Presidio,
GLiNER, OpenMed, or local models without redesigning the desktop application.

6. The three decisions I would make now

First, build the application as a local Python desktop product, not a locally hosted web application.
PySide6 gives you a practical cross-platform interface while keeping your existing Python NLP work
reusable.

Second, make Safe Harbor-oriented de-identification with mandatory physician review the first release.
Do not promise automatic HIPAA compliance or fully autonomous de-identification. The legal
determination depends on the output and the applicable method, not the software label.

Third, treat cloud AI as a separate integration milestone. You can deliver substantial physician value
without cloud dependencies, and add an approved OpenAI or Azure configuration when the security
and contractual arrangements are ready.

My proposed first technical milestone would be a working Windows/Mac prototype that accepts a
clinical PDF or Word document, runs Presidio and GLiNER locally, displays highlighted PHI, and
produces a physician-reviewed redacted copy.

That gives you an end-to-end foundation for the more advanced OpenMed, OCR, and HIPAA-eligible
AI components without making the initial product unnecessarily complex.

Exiting Apps

App1: Piixie

Piixie publishes no benchmark or accuracy figures, and its listed clients and testimonials can’t be
verified anywhere outside its own site. I also found no market-share data for Piixie or for the libraries it
uses. Below is what can be established.

The product and company

      ●​ What it is: a desktop app (Mac, Windows, Linux), a shared on-premise server, a CLI and an
         API. It finds personal data in documents and either blacks it out, swaps in placeholders like
         [NAME_1], or substitutes fake values. A browser extension does the same for chats with tools
         like ChatGPT. (piixie.ai, architecture)
      ●​ Age: the changelog begins with the first public release on May 25, 2026, so the product is
         about five months old. The latest entry is June 12, 2026. (changelog)
      ●​ Owner: a product of Gigantics, legal entity Data Giant S.L. Gigantics is a Madrid company that
         sells test-data masking and synthetic-data tools for databases. (piixie.ai, Gigantics DEV profile,
         Gigantics YouTube)
   ●​ Not found: founders, founding year, funding, headcount, or any independent press coverage. I
      couldn’t open gigantics.io from here.

Benchmark and accuracy

   ●​ No figures anywhere I could reach. The homepage, architecture page, detection docs and
      changelog give no recall, precision, F1 or test-set results. The only claims are qualitative, such
      as “AI finds PII that regex and rules miss,” and that reasoning mode helps on “tricky
      documents.” (PII detection docs, changelog)
   ●​ No list of detected types. The docs give examples only, not a list you could map to HIPAA’s
      18 identifiers.
   ●​ The one number is a testimonial: “80% less data-prep time,” which measures speed, not
      accuracy.
   ●​ Independent evidence on similar tools is mixed. One vendor-run comparison (John Snow
      Labs) tested OpenPipe PII-Redact, a small open-source LLM redactor:
          ○​ On general text, it fully matched 96% of entities.
          ○​ On clinical notes, it fully matched only 37% and missed 55% outright.
          ○​ Its F1 for clinical locations was 0.11 and for ages 0.00.
          ○​ The author sells a competing product, so treat this as directional only. (Medium, John
              Snow Labs)

Libraries and components it uses

         Component                    Role in Piixie                 Adoption evidence

 Google Gemma (bundled          Does all the detection;      Google reported over 1 billion
 local model)                   also reads images            Gemma downloads and over
                                directly instead of          100,000 community variants on
                                running OCR                  August 20, 2026 (Google)

 llama.cpp                      Runs the Gemma model         Widely used open-source
                                locally                      inference engine; I couldn’t verify
                                                             current figures

 Faker                          Generates the fake           Standard open-source fake-data
                                replacement values           library; I couldn’t verify download
                                                             figures

 Your own model (AWS            Optional replacement for     Not applicable
 Bedrock, Azure OpenAI,         the bundled model
 Ollama, any
 OpenAI-compatible API)

Sources for the component list: changelog, architecture, PII detection docs.

   ●​ Model size isn’t stated. Piixie names “Medium” and piixie-local-llm-large options but
      not which Gemma version or how large.
   ●​ Detection is the model alone. The docs describe no rules layer, Presidio, spaCy, GLiNER, or
      checksum checks on numbers like SSNs.
   ●​ Market share: no reliable source publishes market share for open-source building blocks like
      these, and none exists for Piixie itself. The Gemma download count is the only solid adoption
      figure I found.
   ●​ Why the figures are missing: I couldn’t reach GitHub, PyPI or npm from here. I left out a
      third-party Ollama download figure because its source was weak.

Major clients: none verifiable

   ●​ Logo row: Meridian, Vaultline, DataShield, NexaCore, Arctura, Privexa, Cipherion, OmniTrust.
      The names appear with no context and no case studies. (piixie.ai)
   ●​ Testimonials: attributed to MedSecure Health, NeuralForge AI, Navarro & Ruiz Abogados,
      Banco Iberia Digital, InsureTech Global, GovTech Latam, DataBridge Brasil and Cipherion
      Labs.
   ●​ Search results: searches for “Banco Iberia Digital,” “Cipherion Labs,” “Privexa” and
      “NeuralForge AI” turned up no matching real companies. That doesn’t prove the names are
      placeholders, but I can’t confirm any of them is a real customer.
   ●​ Pricing page: names no customers and gives no usage figures. (pricing)

Pricing

   ●​   Free: $0, outputs carry a watermark.
   ●​   Pro: $9.99/month for 20 documents.
   ●​   Business: $99/month for 200 documents, including batch and CLI.
   ●​   On-Premise: $999/month per server, unlimited documents.
   ●​   Hosted: $1 per document, processed on their servers.
   ●​   Custom: price on request; adds SSO, audit logging and dedicated support.

Source: pricing.

Compliance claims to treat with care

   ●​ “Designed to support” only. The compliance page says Piixie “helps” with HIPAA, SOC 2,
      ISO 27001 and others. It names no certification, audit report, auditor or attestation.
      (compliance)
   ●​ “No BAA required” is true only when nothing leaves your site. That covers the desktop
      app and an on-premise server. The Hosted plan processes documents on Piixie’s servers. A
      vendor that handles PHI for a covered entity is a business associate under the HIPAA
      definitions in 45 CFR 160.103 and needs a BAA. I found no BAA offer. (eCFR 160.103)
   ●​ Redaction alone doesn’t make data “de-identified” under HIPAA. That requires Safe
      Harbor (all 18 identifiers removed, and no actual knowledge that the rest could identify
      someone) or a documented Expert Determination. Without a published recall figure or an
      identifier mapping, there is no basis yet for either. (45 CFR 164.514, HHS guidance)

How it compares to the pipeline we built

   ●​ Piixie is stronger on file handling and ease of use: PDFs, scans, images and
      spreadsheets, and a desktop app non-technical staff can use. Our pipeline handles text
      only for now; OCR is phase 2.
   ●​ It is weaker on the evidence a HIPAA program needs:
           ○​ No measured recall.
           ○​ No second detector checking the output.
           ○​ No release gate or review queue.
           ○​ Only one model doing all the detection.

If you’re considering it, the most useful next step is to run it on the same 40 synthetic notes our
benchmark uses, through its CLI or on-premise server, and score it with the same metrics. That would
give the accuracy figures Piixie doesn’t publish. I can set that up if you install the trial and share the
CLI output, or the server address if it runs somewhere I can reach.

App 2: Proof Nano (https://www.proofagent.ai/research/ai-shield-nano)

I couldn’t confirm the 0.935 claim, and the chart alone can’t tell you how ProofAgent Nano would do on
clinical PHI. I couldn’t open the AI Shield Nano page from here, so the chart figures come from your
screenshot. Everything else comes from ProofAgent’s other pages and outside sources.

The company

   ●​ ProofAgent sells a safety platform for AI agents: adversarial testing, release gates (PASS,
      REVIEW or BLOCK), audit records, and a local proxy that masks sensitive data before
      sessions in tools like Claude Code, Codex and Cursor leave the device. (proofagent.ai)
   ●​ Nano is a minor part of the business. The homepage describes it as a compact small
      language model for guardrails, with a test bench in the Runner. Its runtime gateway and SDK
      are listed as planned, not available.
   ●​ Founder: Fouad Bousetouane, Ph.D., a Lecturer in Generative AI at the University of Chicago.
      Location, founding date, team size, funding, customers and pricing are not stated. (about, tiers)
   ●​ Compliance wording:
          ○​ The security page says “SOC 2 Type II aligned” and “HIPAA-ready BAAs available for
               healthcare customers.”
          ○​ “Aligned” is not an audit or attestation; no auditor or report is named.
          ○​ The BAA offer is a positive sign, but it covers the platform, not Nano’s accuracy.
               (security)

Why the 0.935 can’t be verified

   ●​ No paper or download. The research index lists five papers, all on agent evaluation; none
      covers Nano, PII or a benchmark. I found no Hugging Face weights, GitHub code or arXiv
      paper for Nano, and no independent mention of it. (research)
   ●​ The chart doesn’t say what it measures. It gives no metric (F1? recall? span or token
      level?), no task list beyond naming “privy,” no task weights, and no confidence intervals.
   ●​ Most of the lead is within noise. Nano leads OpenMed by 0.017. With no confidence
      intervals, that may not be a real difference.
   ●​ The hardest task, privy, isn’t clinical text.
          ○​ It is synthetic data generated from API specifications: JSON, SQL, HTML and XML
              records.
          ○​ Its 26 labels have no medical identifiers such as MRN or health plan ID.
          ○​ Nano’s largest lead is on this task, which tells you little about clinical notes. (beki/privy)
   ●​ The benchmark data may overlap with Nano’s training data. Public PII models are mostly
      trained on the same synthetic sets (AI4Privacy, Nemotron-PII, Gretel, Privy-style data).
      OpenMed’s privacy-filter-multilingual-v2 card lists exactly those sources. ProofAgent doesn’t
      disclose Nano’s training data, so you can’t rule out that it was trained on data like the test set.
      (OpenMed card)
   ●​ Competitor scores depend heavily on how the test is wired. In one independent harness
      (an October 2026 pull request in the open-source llm-redact project), two small setup fixes
      changed scores dramatically. (llm-redact PR #104)
          ○​ A prompt fix raised Knowledgator’s person-name recall from 0.27 to 0.77.
          ○​ A span-boundary fix raised OpenMed’s exact person-name recall from 0.00 to 0.67.
          ○​ A vendor running its rivals through its own setup can understate them by a lot unless it
              publishes the setup.
What the competitor entries probably are


    Chart entry             Likely model                              Notes



 OpenMed 1.4B          An OpenMed fine-tune      The base is a 1.4B mixture-of-experts model
                       of                        with about 50M parameters active per token,
                       openai/privacy-fi         so “1.4B” overstates the compute next to
                       lter                      Nano’s 98M. (OpenMed card) This is not the
                                                 44M OpenMed model in our pipeline.



 OpenAI filter 1.4B    openai/privacy-fi         Scored 0.714, far below its own OpenMed
                       lter                      fine-tune, which fits fine-tuning on similar
                                                 data.



 MS Presidio 106M      Not determinable          Presidio is a framework, not a single model.
                                                 Its score depends on which NER model and
                                                 recognizers were configured. I don’t know
                                                 what “106M” refers to.



 Knowledgator          GLiNER-family models      Variants and thresholds not stated.
 677M, NVIDIA
 GLiNER 445M




What other evidence suggests

   ●​ Small, specialized models can beat large ones on general PII. A Protegrity paper from
      October 2026 reports typed recall of 0.915 and precision of 0.907 on its own test set, which is
      consistent with Nano’s claim being plausible. (arXiv 2610.30518)
   ●​ General-PII scores don’t carry over to clinical notes. In the John Snow Labs comparison,
      two models that did well on general text missed more than half of clinical PHI entities. (Medium,
      John Snow Labs)

For your use

Treat 0.935 as a vendor marketing figure until ProofAgent provides:

   1.​ The metric definition and scoring code.
   2.​ The task list with per-task, per-label scores, including HIPAA-relevant types (names, dates,
       MRN, health plan IDs, addresses).
   3.​ Nano’s training data sources, to check overlap with the test sets.
   4.​ The exact competitor model IDs, versions and thresholds.
   5.​ Results on clinical text (for example the i2b2 2014 or n2c2 de-identification sets) or on a
       sample of your own notes.
   6.​ Model weights or a trial endpoint you can run yourself.
If they provide item 6, I can run Nano through the same 40-note benchmark and gate metrics we used
for OpenMed and GLiNER2. That would give a directly comparable leak count on clinical-style text.


Appendix: PII Machine Learning & Model Performance (Data Security)
If you are evaluating how well a model, scanning tool, or software regex detects and masks
Personally Identifiable Information (PII) at scale (often measured in Megabytes/Gigabytes of
text data or token throughput), performance is measured using statistical classification
metrics: [1]

   ●​ Precision: Measures how accurately the system flags PII. It answers: Of all the data
      predicted as PII, how much was actually PII? High precision avoids excessive false
      positives (over-redaction). [1, 2]
   ●​ Recall (Sensitivity): Measures the system's coverage. It answers: Of all the actual PII
      hidden in the data, how much did the system catch? High recall ensures sensitive data is
      not leaked. [1, 2]
   ●​ F1-Score: The balanced harmonic mean of precision and recall. In comprehensive
      industry evaluations like PIIBench, span-level F1 is considered the definitive metric for
      ranking system robustness across complex data streams. [1, 2, 3]
   ●​ Throughput & Latency (MB/s): The raw operational performance measuring how many
      megabytes (MB) of data per second a pipeline can scan, mask, or tokenize under load.

```
