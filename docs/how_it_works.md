## Pipeline

1. **Normalize.** The detectors read one plain form of the text: accents composed (Unicode NFC), one kind of space, apostrophe and dash, plain digits, no zero-width characters or soft hyphens, which can split a name. Every place found in it leads back to whole letters of the file, and what is not replaced is shared as the file wrote it (`deid/plain_text.py`).
2. **Detect.** Each selected engine scans the whole note independently, down to a score floor of 0.15:
   - `rules`: clinical regex (labelled IDs such as MRN, Member ID, NPI; dates; ages; addresses; titled and field-labelled names) plus Presidio pattern recognizers.
   - `gliner2`: Fastino GLiNER2-PII (205M, Apache-2.0).
   - `openmed`: OpenMed clinical PII model (44M, Apache-2.0).
   - `spacy`, `nvidia`, `ahds`: optional.
3. **Filter.** Labels are mapped to one taxonomy. Durations, bare years and role words are dropped.
4. **Adjudicate.**
   - Spans scoring 0.30 and up are unioned, so a character flagged by any engine is transformed. Scores are never averaged across engines.
   - A labelled rule decides the type of structured identifiers. Adjacent name parts are joined, and field labels such as "MRN:" stay readable.
   - Candidates between 0.15 and 0.30 of any Safe Harbor type, and ages over 89, become **near misses** when no accepted span covers them; weak ones of other types (a state, a profession, a younger age) are dropped. Above 0.30 a model's finding is dropped only when the text proves it harmless (D-59), and a word of a name the file already holds is never dropped in silence (D-73). One example is a lower-case relative's name after a kinship word ("her daughter alicia"). Near misses are not transformed; they send the note to review.
5. **Transform.**
   - **Safe Harbor:** identifiers become type tags; dates keep the year (withheld when an age over 89 appears); ZIP keeps 3 digits (000 if restricted); ages over 89 become 90+.
   - **Surrogate:** keyed, consistent replacements and a per-patient date shift. Requires an Expert Determination before external release.
   - **Tag:** every identifier becomes its type label.
6. **Verify.** The output is re-scanned, ignoring inserted replacements: by the rules always, and by a verifier model from a different family than the detectors: `openmed` in the app and on the command line. The pipeline used by itself has none unless `DEID_VERIFY_ENGINES` names one.
7. **Release gate.** PASS when verification finds nothing and there are no near misses. Columns of amounts and of fixed words, and words the clinic keeps on its list, are left out of both checks on purpose: a column only when its header and every value allow it, a word never when it is a patient's name. Otherwise REVIEW, with counts by reason. A REVIEW download needs the user's acknowledgment, and batch output separates `passed_checks/` from `needs_review/`. Passing the checks is not an approval: nobody has reviewed those files.
8. **Audit.** Each run records the gate result, reason counts, entity counts, timings and per-span engine evidence. It never records the text.

## What it does not do

- Quasi-identifier risk: rare diagnoses, small towns and unusual event sequences are not assessed.
- DICOM and handwriting. Pictures and scanned pages are read with text recognition on the computer; a page that cannot be read blocks the file.
- Names written entirely in lower case are frequently missed by every engine.
- HIPAA de-identification itself. Output is de-identified only after validation on your own data and a documented Safe Harbor or Expert Determination process.

## Security of the earlier cloud prototype (not part of the app, D-6)

- **Sign-in first.** Azure Container Apps signs users in with Microsoft Entra ID before any request reaches the app. The app then requires the `Deid.User` or `Deid.Admin` role and denies everything else.
- **Nothing stored.** Notes and results live only in the session's memory. They are cleared after 15 minutes of inactivity, or 60 seconds after the browser disconnects.
- **Audit without PHI.** Each sign-in, denial, run, download and timeout is one JSON event with the user's id and counts. Note text is never logged, and error details are never shown or logged.
- **Fail closed.** If the surrogate key is missing or weak, or an unknown engine is configured, the app stops instead of falling back to defaults.
- **Offline models.** Models are pinned and built into the image, and the container has no outbound internet access.
