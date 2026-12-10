const CODE = "Replaced with a code";

// Safe Harbor list, 45 CFR 164.514(b)(2)(i)(A)-(R), and what ClinicSafeAI does with each.
const IDENTIFIERS: [string, string, string][] = [
  ["A", "Names", CODE],
  ["B", "Street addresses, cities, counties and other places smaller than a state; ZIP codes",
    "Replaced with a code; the state is kept; ZIP codes keep the first three digits, or 000 for small areas"],
  ["C", "Dates (other than the year) and ages over 89", "Only the year is kept; ages over 89 are shown as 90+ and the year is withheld"],
  ["D", "Telephone numbers", CODE],
  ["E", "Fax numbers", CODE],
  ["F", "Email addresses", CODE],
  ["G", "Social Security numbers", CODE],
  ["H", "Medical record numbers", CODE],
  ["I", "Health plan beneficiary numbers", CODE],
  ["J", "Account numbers", CODE],
  ["K", "Certificate and licence numbers", CODE],
  ["L", "Vehicle identifiers, serial numbers and licence plates", CODE],
  ["M", "Device identifiers and serial numbers", CODE],
  ["N", "Web addresses (URLs)", CODE],
  ["O", "IP addresses", CODE],
  ["P", "Biometric identifiers, such as finger and voice prints", "Not found in text; pictures and recordings are never included in the download"],
  ["Q", "Full-face photographs and comparable images", "Pictures are never included; scanned pages stop the file"],
  ["R", "Any other unique identifying number, characteristic or code", "Replaced with a code when found; you mark anything else"],
];

/** R8.1: how the check works, in plain language. No compliance claims (invariant 8). */
export function Help() {
  return (
    <div className="page help">
      <h1>How ClinicSafeAI checks a file</h1>
      <p>
        ClinicSafeAI runs only on this computer. The file, the original names and the codes never leave it. The
        only thing that leaves is the version you approve and download or copy.
      </p>
      <h2>The 18 Safe Harbor identifiers and what happens to each</h2>
      <p className="muted">
        For the patient and for relatives, employers and household members (45 CFR 164.514(b)(2)). A code looks like
        [PATIENT-7K3Q9F]; the same name gets the same code every time.
      </p>
      <table className="id-table">
        <tbody>
          {IDENTIFIERS.map(([ref, what, how]) => (
            <tr key={ref}><th scope="row">{ref}</th><td>{what}</td><td>{how}</td></tr>
          ))}
        </tbody>
      </table>
      <h2>Your part</h2>
      <ul>
        <li>Items marked <strong>Needs your check</strong> are hidden until you choose Remove or Keep.</li>
        <li>Click a word, or select any text, that the check missed and choose its type to replace it. Tick
          "everywhere else" to replace the same words wherever they appear in the file; "Take back" undoes it.</li>
        <li>A PDF or a picture opens on its <strong>Pages</strong>: the page as uploaded beside the page to share (for a PDF,
          exactly as it will be saved). Choose <strong>Mark text</strong> to draw a box round words the check missed, or
          <strong>Cover area</strong> to paint over anything else that must not be shared, such as a signature, a photo or
          handwriting. A spreadsheet opens as a grid with its sheets as tabs.</li>
        <li>Click an item to keep it hidden, show it as written, or replace it as another type. To change the wording that
          is shared, select it in the version to share and type your own; wording that names or numbers a person is
          refused.</li>
        <li><strong>Undo</strong> and <strong>Redo</strong> (Ctrl+Z, Ctrl+Shift+Z) take back and repeat your steps. J and K
          move between items; H hides the item and S shows it as written.</li>
        <li>For a table, the review counts the rows whose age, sex, ZIP code, year, race or diagnosis together point to fewer
          than five people, and offers to group ages, show years as decades or leave a column out.</li>
        <li>In Settings, <strong>Clinic word lists</strong> name words to replace in every file (staff and ward names) and
          clinic terms never to replace on their own. They are kept in the encrypted vault.</li>
        <li>Approve only when you know of no remaining information that could identify the patient. Approval is
          recorded with the time, without any patient details.</li>
      </ul>
      <h2>Limits</h2>
      <ul>
        <li>The check is automatic and can miss things, especially unusual spellings and details written in free
          text, such as a rare job or a small town. Your review is what makes the result a Safe Harbor candidate.</li>
        <li>Text in scanned pages and pictures is read on this computer and checked like typed text. Words that
          can't be read clearly, photos, signatures and handwriting are left out of text downloads and painted over
          in PDF and picture downloads. Faces, barcodes and QR codes are found and named, always painted over, and the
          content of a code is checked too. Embedded objects and macros can't be checked; files that contain them
          can't be shared.</li>
        <li>Use only your practice's AI service covered by a Business Associate Agreement, never a personal account.</li>
      </ul>
      <h2>Restore names</h2>
      <p>
        Paste the AI answer into Restore names, or choose the file it gave you, and enter your PIN. The codes are
        replaced with the stored details, which are kept encrypted on this computer. A file comes back as the same
        type of file: text, Word, Excel, CSV, PDF or a picture. In a PDF download of this app the codes are replaced in
        its text; in other PDFs and in pictures the details are written over the codes that can be read. Dates and ages were shortened, not coded, so
        they stay as they are in the answer.
      </p>
      <h2>Download types</h2>
      <p>
        The download is offered first in the same type as your file: a Word file gives a Word file, an Excel workbook a
        workbook, a PDF a PDF and a picture a picture. Word and Excel downloads keep the layout of your file (styles,
        tables, headers, column widths) but carry only the shared wording: no comments, tracked changes, properties or
        pictures. A PDF download has the same pages and layout, with the shared wording as real text you can select.
        Markdown and plain text are always available too.
      </p>
    </div>
  );
}
