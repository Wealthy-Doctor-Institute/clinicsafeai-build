"""Every refusal of the engine service: a stable code, the HTTP status and what the physician reads.

The messages say what to do next, in plain words (spec 7.3), and never hold a detail of a file. The
app has a window of its own, so none of them asks to refresh or reload a page (D-56)."""

from __future__ import annotations

from contracts import VAULT_ERROR_STATUS, VaultError

# code -> (HTTP status, plain-language message that says what to do next; spec 7.3). No PHI.
PROBLEMS: dict[str, tuple[int, str]] = {
    "unauthorized": (401, "This request was not accepted. Please restart the app and try again."),
    "bad_host": (400, "This request was not accepted. Please restart the app and try again."),
    "not_found": (404, "That action is not available. Please restart the app and try again."),
    "method_not_allowed": (405, "That action is not available. Please restart the app and try again."),
    "invalid_request": (422, "That request could not be read. Please try again."),
    "file_too_large": (413, "This file is too large to check. Please split it into smaller files and try again."),
    "unsupported_type": (415, "This type of file is not supported yet. Please use a text, Word, Excel, CSV, PDF or "
                              "picture (PNG, JPEG, TIFF) file."),
    "unreadable_file": (415, "This file could not be read. Please check that it opens normally, then try again."),
    "macro_file": (415, "Word and Excel files that can hold macros (.docm, .xlsm) are not read, so this file can't "
                        "be shared. Save it as .docx or .xlsx, then add it again."),
    "empty_file": (422, "This file is empty: there is no text in it to check."),
    "nothing_read": (422, "No text could be read in this file, so it can't be checked or shared. A scanned page or "
                          "a picture needs text that can be read; handwriting is not read."),
    "page_too_large": (413, "This page is too large to show here. It can still be checked and shared as text."),
    "text_too_long": (413, "This is too much text to check in one go: more than 1,000,000 characters. Please "
                           "split it into smaller parts and check each one."),
    "covered_text": (409, "An area you covered holds text. Covered areas are painted over in a PDF or picture "
                          "download only, so this download would still contain that text. Choose the PDF or "
                          "picture download, or mark the words in the text so they are replaced everywhere."),
    "job_not_found": (404, "This file is no longer open. Please add it again."),
    "finding_not_found": (404, "That item is no longer in this file. Please close the file and open it again from New file."),
    "unit_not_found": (404, "That part of the file could not be found. Please close the file and open it again from New file."),
    "wrong_state": (409, "This file can't be changed right now. Please add it again to start over."),
    "changed_meanwhile": (409, "This file changed while it was being checked, so nothing was approved or saved. Please "
                               "look at it again, then confirm."),
    "not_a_review_item": (409, "That item can't be changed this way. A word you marked yourself is taken back "
                               "with Take back; any other replaced word can be kept hidden or shown as written."),
    "page_not_found": (404, "That page could not be found. Please close the file and open it again from New file."),
    "invalid_area": (422, "That area could not be used. Please draw it again on the page."),
    "area_not_found": (404, "That covered area is no longer in this file. Please close the file and open it again from New file."),
    "too_many_areas": (422, "No more areas can be covered in this file."),
    "needs_ocr": (422, "Reading PDF pages and pictures needs the text recognition component, which is not "
                       "installed on this computer. Please choose a text download, or contact support."),
    "restore_type": (415, "Names can be restored in the types of file this app works with: text, Word, Excel, "
                          "CSV, PDF and pictures (PNG, JPEG, TIFF). Please choose one of those."),
    "restore_unreadable": (422, "This file could not be read to restore names. Please check that it opens "
                                "normally, or paste the text instead."),
    "unknown_category": (422, "Please choose a type for the selected text from the list."),
    # editing (contract 0.8.0, D-46)
    "wording_has_identifier": (422, "Your wording contains a detail that identifies a person (a name, number, date "
                                    "or place). Please write it without that detail."),
    "edit_cuts_item": (422, "Your selection cuts through a replaced item. Please select the whole item, or text "
                            "beside it."),
    "nothing_there": (422, "There is no text in the box you drew. Please draw it around the words to mark."),
    "cancelled": (409, "This file was stopped before its check finished. Please add it again."),
    # picture checks, table risk, word lists (contract 0.9.0, D-47)
    "column_not_found": (422, "That column can't be made coarser. Choose a column of ages, years, ZIP codes, race or "
                              "diagnoses."),
    "invalid_word_lists": (422, "A word list could not be saved. Each always-replace entry needs a type; a never-replace "
                                "entry must be a word or a name, not a number, a date, an email or a web address."),
    "word_lists_not_available": (501, "Word lists are not available in this mode."),
    # remembered decisions (contract 0.12.0, D-53)
    "cannot_remember": (409, "Only an ordinary word can be shown as written in later files. A name, a number, an "
                             "address or a contact detail is decided in each file."),
    "invalid_selection": (422, "That selection could not be used. Please select the text again."),
    "not_ready": (409, "Some items still need your check. Please review them, then approve."),
    "attestation_required": (409, "Please tick the confirmation box before you approve."),
    "download_check": (409, "Some words read as identifying once the file is laid out for download. "
                            "Please check the highlighted items, then approve."),
    "not_approved": (409, "This file has not been approved yet. Please review and approve it first."),
    "format_not_allowed": (422, "That download format is not available for this file. Please choose another."),
    "header_not_available": (422, "The header line is not available yet. Please download without it."),
    "format_not_possible": (422, "This file can't be saved in that format. Please choose Word or plain text instead."),
    "export_not_available": (501, "Downloads are not available in this version. Please contact support."),
    "export_blocked": (409, "The download was stopped because it may still contain patient details. "
                            "Please review the file again."),
    "report_not_available": (501, "The report is not available in this version yet."),
    "restore_not_available": (403, "Restoring names is not set up on this computer yet. Please contact support."),
    "pin_required": (403, "That PIN was not accepted. Please enter your PIN and try again."),
    # vault (contract 0.2.0, spec 9.4): codes from contracts.VAULT_ERROR_STATUS
    "vault_not_set_up": (409, "ClinicSafeAI is not set up on this computer yet. Please choose your PIN first."),
    "vault_exists": (409, "ClinicSafeAI is already set up on this computer."),
    "vault_locked": (423, "ClinicSafeAI is locked. Please enter your PIN to continue."),
    "wrong_pin": (403, "That PIN was not accepted. Please try again."),
    "pin_locked": (423, "Too many wrong PINs. Please wait a few minutes, then try again."),
    "recovery_failed": (403, "That recovery passphrase did not work. Please check it and try again."),
    "recovery_locked": (423, "Too many wrong recovery passphrases. Please wait a few minutes, then try again."),
    "invalid_pin": (422, "Please choose a PIN of 6 to 64 characters."),
    "invalid_retention": (422, "Please enter how many days to keep records: a whole number from 1 to 3650."),
    "invalid_token": (422, "Please enter a patient code, for example [PATIENT-7K3Q9F]."),
    # contract 0.11.0 (D-52): the saved names are here, the way into them is not
    "recovery_needed": (409, "This computer does not have the key to your saved names, so your PIN cannot open "
                             "them. Please use your recovery passphrase."),
    "vault_other_version": (409, "The names saved on this computer were written by another version of "
                                 "ClinicSafeAI. Please install the newest version, then try again."),
    "key_store_unavailable": (503, "ClinicSafeAI could not get the key to your saved names from this computer. "
                                   "Nothing was changed. Please close ClinicSafeAI, open it again and try once more."),
    "vault_not_available": (501, "The vault is not available in this mode."),
    "internal_error": (500, "Something went wrong while checking this file. Please try again or contact support."),
    # workspace (contract 0.4.0)
    "task_not_found": (404, "That task is no longer in the history. Please open History again."),
    "invalid_preferences": (422, "That setting could not be saved. Please check the values and try again."),
    "testlab_busy": (409, "A test is already running. Please wait for it to finish."),
    "testlab_not_found": (404, "That test result is no longer available. Please run the test again."),
    "testlab_not_available": (501, "The test lab is not available in this mode."),
}


# Files people often have that need saving in another type first (R3.7, D-56): what to do, by extension.
SAVE_FIRST = {
    ".doc": "This is an older Word file (.doc). Open it in Word, save it as .docx, then add it again.",
    ".xls": "This is an older Excel file (.xls). Open it in Excel, save it as .xlsx, then add it again.",
    ".rtf": "This type of text file (.rtf) is not read. Open it in Word, save it as .docx, then add it again.",
    ".odt": "This type of text file (.odt) is not read. Save it as .docx, then add it again.",
    ".ods": "This type of spreadsheet (.ods) is not read. Save it as .xlsx, then add it again.",
    ".pages": "Pages files are not read. In Pages, choose File, Export To, Word, then add the .docx file.",
    ".numbers": "Numbers files are not read. In Numbers, choose File, Export To, Excel, then add the .xlsx file.",
    ".tsv": "This type of table (.tsv) is not read. Save it as CSV or .xlsx, then add it again.",
    ".heic": "Photos in the HEIC format are not read. Save the photo as JPEG or PNG, then add it again.",
}


class Problem(Exception):
    """A refused request: stable code, plain-language message, optional reason counts."""

    def __init__(self, code: str, reasons: dict[str, int] | None = None, status: int | None = None,
                 retry_after_seconds: int | None = None, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status, self.message = PROBLEMS[code]
        if message:                         # fixed text from an adapter: why this file is not read. No PHI.
            self.message = message
        if status is not None:
            self.status = status
        self.reasons = reasons
        self.retry_after_seconds = retry_after_seconds

    @classmethod
    def from_vault(cls, exc: VaultError, status: int | None = None) -> "Problem":
        return cls(exc.code, status=status or VAULT_ERROR_STATUS[exc.code],
                   retry_after_seconds=exc.retry_after_seconds)

    def body(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.reasons:
            out["reasons"] = self.reasons
        if self.retry_after_seconds is not None:
            out["retry_after_seconds"] = self.retry_after_seconds
        return out
