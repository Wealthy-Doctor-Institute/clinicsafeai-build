"""Every refusal of the engine service: a stable code, the HTTP status and what the physician reads.

The messages say what to do next, in plain words (spec 7.3), and never hold a detail of a file. The
app has a window of its own, so none of them asks to refresh or reload a page (D-56)."""

from __future__ import annotations

import errno
import sys

from contracts import VAULT_ERROR_STATUS, VaultError

# macOS 15 and later ask before an app may reach another computer of the network, and a refusal looks like a server that is off.
_MAC_NETWORK = (" On this Mac, ClinicSafeAI also has to be allowed in System Settings, Privacy & Security, Local Network; then try "
                "again.") if sys.platform == "darwin" else ""

# code -> (HTTP status, plain-language message that says what to do next; spec 7.3). No PHI.
PROBLEMS: dict[str, tuple[int, str]] = {
    "unauthorized": (401, "This request was not accepted. Please restart the app and try again."),
    "bad_host": (400, "This request was not accepted. Please restart the app and try again."),
    "not_found": (404, "That action is not available. Please restart the app and try again."),
    "method_not_allowed": (405, "That action is not available. Please restart the app and try again."),
    "invalid_request": (422, "That request could not be read. Please try again."),
    "too_many_files": (409, "Too many files are open. Please close some of them, then add this one again."),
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
    "restore_fetches": (422, "This file gets something from the internet or from another file when it is opened, and could send a "
                             "name out with it. No names were put back. Copy its text and paste it into Restore names instead."),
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
    "word_lists_changed": (409, "Somebody else changed the word lists in the meantime. Please try again."),
    "invalid_word_lists": (422, "A word list could not be saved. Each always-replace entry needs a type; a never-replace "
                                "entry must be a word or a name, not a number, a date, an email or a web address."),
    "word_lists_unreadable": (503, "The clinic's word lists could not be read, so the file was not checked. Please lock ClinicSafeAI, "
                                   "unlock it and try again. If it happens again, open Settings and save the word lists once more."),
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
    "pin_locked": (423, "Too many wrong PINs. Please wait, then try again."),
    "no_pin": (409, "There is no PIN on this computer yet. Please choose one in Settings, then try again."),
    "password_locked": (423, "Too many wrong passwords. Please wait, then try again."),
    "password_needed": (423, "Please sign in with your password."),
    "recovery_failed": (403, "That recovery passphrase did not work. Please check it and try again."),
    "recovery_locked": (423, "Too many wrong recovery passphrases. Please wait a few minutes, then try again."),
    "invalid_pin": (422, "Please choose a PIN of 6 to 64 characters that is harder to guess: not one character again and again, "
                         "and not a plain run such as 123456."),
    "invalid_retention": (422, "Please enter how many days to keep records: a whole number from 1 to 3650."),
    "invalid_token": (422, "Please enter a patient code, for example [PATIENT-7K3Q9F]."),
    # contract 0.11.0 (D-52): the saved names are here, the way into them is not
    "recovery_needed": (409, "This computer does not have the key to your saved names, so they can't be opened "
                             "here. Please use your recovery passphrase."),
    "vault_other_version": (409, "The names saved on this computer were written by another version of "
                                 "ClinicSafeAI. Please install the newest version, then try again."),
    "vault_damaged": (409, "The file with the saved names is damaged, so ClinicSafeAI can't open it. Your password and your "
                           "recovery passphrase are not the reason. Put back a copy of it: see “The file with the saved names is "
                           "damaged” in the install guide."),
    "key_store_unavailable": (503, "ClinicSafeAI could not get the key to your saved names from this computer. "
                                   "Nothing was changed. Please close ClinicSafeAI, open it again and try once more."),
    "vault_not_available": (501, "The vault is not available in this mode."),
    "disk_full": (507, "The disk where ClinicSafeAI keeps the names is full. Nothing that was saved is lost. Make some room on it, "
                       "then try again."),
    "internal_error": (500, "Something went wrong while checking this file. Please try again or contact support."),
    # clinic server (contract 0.16.0, D-62)
    "signed_out": (401, "You are signed out. Please sign in again."),
    "sign_in_refused": (403, "That did not match. Check your login, your password and the six digits that show in your "
                             "authenticator app now. Each code works once: after using one, wait for the next. If new digits are "
                             "refused too, check the date, time and time zone of your phone and of the clinic's server."),
    "sign_in_wait": (423, "Too many wrong tries. Please wait a few minutes, then try again."),
    "wrong_password": (403, "That password was not accepted. Please try again."),
    "start_refused": (403, "That first sign-in code did not work for this login. It can be used once, within three days. "
                           "Ask whoever manages ClinicSafeAI for a new one."),
    "code_refused": (403, "Those six digits did not match. Type the ones that show in your authenticator app now. If new digits are "
                          "refused too, check the date, time and time zone of your phone and of the clinic's server."),
    "enrolment_over": (409, "This took too long. Please start your first sign-in again."),
    "invalid_password": (422, "Please choose a password of 10 to 128 characters that is harder to guess: not one character again and "
                              "again, and not a plain run such as 1234567890."),
    "invalid_account": (422, "Please check the fields: a name, a login of 3 to 40 letters, digits, dots or dashes, and at "
                             "least one thing the person may do."),
    "login_taken": (409, "Somebody already has that login. Please choose another."),
    "account_not_found": (404, "That person is no longer on the list."),
    "last_manager": (409, "Somebody has to manage ClinicSafeAI. Let another person manage it first, then change this."),
    "own_account": (409, "You can't do this to yourself. Another manager can do it for you."),
    "not_allowed": (403, "You can't do this with your sign-in. Ask whoever manages ClinicSafeAI."),
    "clinic_set_up": (409, "This server is already set up. Please sign in."),
    "setup_refused": (403, "That set-up code did not work. It is shown on the server when ClinicSafeAI is installed there."),
    "shared_not_found": (404, "That file is no longer shared."),
    "clinic_unreachable": (503, "The clinic's server does not answer. Check that it is on, and that both computers are on the clinic's "
                                "own network, not on a guest network or a VPN. If they are, Windows may call that network public on "
                                "the server and keep other computers out. On the server, open Settings, Network & internet, choose "
                                "the network, and select Private network." + _MAC_NETWORK),
    "invalid_address": (422, "Please type the server's address as it shows on the server, for example clinic-pc."),
    "wrong_server": (403, "The check code does not match this server. Compare it with the one on the server's screen. If it "
                          "is typed right, do not connect, and ask whoever manages ClinicSafeAI."),
    "models_not_loaded": (503, "This file was not checked: the clinic's server could not load its checking models. Ask "
                               "whoever looks after the server to start it again."),
    "clinic_other_version": (409, "The clinic's server has another version of ClinicSafeAI. Install the same version on both."),
    # contract 0.18.0 (D-65)
    "server_not_available": (501, "This copy of ClinicSafeAI can't make a computer the clinic's server. Please install "
                                  "ClinicSafeAI on it and open it from there."),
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


def is_disk_full(exc: BaseException | None) -> bool:
    """Whether a full disk is behind an error, as the system or the vault's database says it (D-65). Its text is compared and
    goes nowhere."""
    while exc is not None:
        if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
            return True
        if type(exc).__module__.startswith("sqlcipher3") and "disk is full" in str(exc):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def is_vault_damaged(exc: BaseException | None) -> bool:
    """Whether a damaged file of saved names is behind an error, as its database says it (F-36): most of such a file can open,
    and the damaged part is met later."""
    while exc is not None:
        if type(exc).__module__.startswith("sqlcipher3") and any(
                said in str(exc) for said in ("is malformed", "is not a database")):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def not_the_file(exc: BaseException | None) -> str | None:
    """The code of an error that says nothing of the file being checked: no room on the disk, or damaged saved names."""
    return "disk_full" if is_disk_full(exc) else "vault_damaged" if is_vault_damaged(exc) else None


def unexpected(exc: Exception) -> "Problem":
    """What a person is told of an error nobody foresaw."""
    return Problem(not_the_file(exc) or "internal_error")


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
