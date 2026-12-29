import { screensFor, useClinic } from "../clinic.ts";

// Safe Harbor list, 45 CFR 164.514(b)(2)(i)(A)-(R), and what ClinicSafeAI does with each.
const CODED: [string, string][] = [
  ["A", "Names"], ["D", "Telephone numbers"], ["E", "Fax numbers"], ["F", "Email addresses"], ["G", "Social Security numbers"],
  ["H", "Medical record numbers"], ["I", "Health plan numbers"], ["J", "Account numbers"], ["K", "Certificate and licence numbers"],
  ["L", "Vehicle identifiers and licence plates"], ["M", "Device identifiers and serial numbers"], ["N", "Web addresses"], ["O", "IP addresses"],
];
const EXCEPTIONS: [string, string, string][] = [
  ["B", "Street addresses, cities, counties and other places smaller than a state", "A code. The state stays; a ZIP code keeps its first three digits, or 000 for small areas."],
  ["C", "Dates, and ages over 89", "Only the year stays. An age over 89 is shown as 90+, and the year is withheld."],
  ["P", "Finger and voice prints", "Not found in text. Recordings are not read."],
  ["Q", "Photographs of a face", "Left out of text, Word and Excel downloads; painted over in PDF and picture downloads."],
  ["R", "Anything else that is unique to a person", "A code when it is found. You mark the rest."],
];
const STEPS: [string, string][] = [
  ["Check", "Identifiers are marked in the original and replaced beside it. You decide where the check is unsure."],
  ["Approve", "You read the version to share and confirm that nothing in it could identify the patient."],
  ["Share", "You download or copy it for an AI service covered by your practice's Business Associate Agreement."],
  ["Restore names", "You paste the AI's answer back, and the codes turn into the real names."],
];
const KEYS: [string, string][] = [
  ["Ctrl+1 to Ctrl+9", "Switch screens"], ["J, K", "Next and previous item"], ["H", "Keep the item hidden"], ["S", "Show the item as written"],
  ["Ctrl+Z", "Undo"], ["Ctrl+Shift+Z", "Redo"], ["Ctrl+F", "Find in the file"], ["Ctrl+PgUp, PgDn", "Previous and next sheet"],
  ["Ctrl+B", "Narrow sidebar"], ["Esc", "Close what is open"],
];

/** R8.1: how the check works, in plain language: the one place for explanation. No compliance claims
 * (invariant 8). */
export function Help() {
  const clinic = useClinic();
  const sharedFiles = screensFor(clinic?.user.roles ?? null).includes("shared");      // whoever only manages has no such screen
  return (
    <div className="page help">
      <h1>How it works</h1>
      <ol className="steps">
        {STEPS.map(([name, what], i) => <li key={name}><span className="n">{i + 1}</span><h2>{name}</h2><p>{what}</p></li>)}
      </ol>
      {clinic ? (
        <p>
          Files are checked and names are kept on your clinic’s own server, without the internet. Between this computer and the
          server everything is encrypted. {sharedFiles
            ? "A file you approve and download is listed under Shared files, and its original is kept there too."
            : "Files that are approved and downloaded are kept there too, with their originals."} Only people your clinic allows
          can have the original or the real names.
        </p>
      ) : (
        <p>
          ClinicSafeAI runs on this computer only, without the internet. The file, the names and the codes never leave it; only
          the version you approve and download or copy does.
        </p>
      )}

      <section>
        <h2>The 18 Safe Harbor identifiers</h2>
        <p>
          Looked for in the patient and in relatives, employers and household members (45 CFR 164.514(b)(2)). These become a
          code such as [PATIENT-7K3Q9F], the same one for the same person every time:
        </p>
        <ul className="letters">{CODED.map(([ref, what]) => <li key={ref}><b>{ref}</b>{what}</li>)}</ul>
        <table className="data">
          <tbody>
            {EXCEPTIONS.map(([ref, what, how]) => <tr key={ref}><th scope="row">{ref}</th><td>{what}</td><td>{how}</td></tr>)}
          </tbody>
        </table>
      </section>

      <section>
        <h2>Checking a file</h2>
        <ul className="points">
          <li><strong>Needs your check</strong> lists each value once. It stays hidden until you decide, and one choice covers every place.</li>
          <li>Click any word the check missed, or select several, to replace it. <strong>Take back</strong> undoes that.</li>
          <li>Click a replaced word to show it as written or to change its type. Select words in the version to share to write
            your own; wording that names or numbers a person is refused.</li>
          <li>On the pages of a PDF or a picture, <strong>Mark text</strong> replaces the words in a box you draw, and <strong>Cover
            area</strong> paints over a signature, a photo or handwriting.</li>
          <li>A spreadsheet opens as one grid: a column that changes has its codes beside it, on a green ground. The buttons at the top
            show both versions side by side, or one of them; the list of columns goes to a column with one click.</li>
          <li>For a table, rows whose age, sex, ZIP code, year, race or diagnosis point to fewer than five people are counted, and you
            can make a column coarser. Safe Harbor does not require this.</li>
          <li>The word lists in Settings replace staff and ward names in every file, or keep clinic terms from being replaced on
            their own; those are still shown to you. A choice you asked to be remembered is listed there too.</li>
          <li>Open files are kept only until ClinicSafeAI is closed or locked. It locks after 15 minutes without use.</li>
        </ul>
      </section>

      <section>
        <h2>Downloads</h2>
        <ul className="points">
          <li>You get the type of file you added. Word, Excel and PDF keep their layout; Markdown and plain text are always there too.</li>
          <li>Comments, tracked changes, properties and pictures are left out. In a PDF or picture download the areas you covered,
            faces, barcodes and QR codes are painted over, and in pictures only the words that were read stay visible.</li>
          <li>Each download is checked again as it is written. Its name never holds the patient's name.</li>
          <li>Approval is recorded with its time and no patient details.</li>
        </ul>
      </section>

      <section>
        <h2>Restore names</h2>
        <ul className="points">
          <li>Paste the AI's answer or give its file, and enter your PIN. A file comes back as the same type.</li>
          <li>In a PDF download of this app the codes are replaced in its text; in other PDFs and in pictures the names are written
            over the codes that can be read.</li>
          <li>Dates and ages were shortened, not coded, so they stay as they are.</li>
        </ul>
      </section>

      <section>
        <h2>Limits</h2>
        <ul className="points">
          <li>The check can miss things, above all unusual spellings and details in free text, such as a rare job or a small
            town. Your review is what makes the result a Safe Harbor candidate.</li>
          <li>Scanned pages and pictures are read on this computer. Words that can't be read clearly, photos, signatures and
            handwriting are not checked, only left out or painted over.</li>
          <li>Embedded objects and macros can't be read, so a file that holds them can't be shared.</li>
          <li>Use only your practice's AI service covered by a Business Associate Agreement, such as ChatGPT for Clinicians or
            Claude for Healthcare on a HIPAA-enabled plan, never a personal account.</li>
        </ul>
      </section>

      <section>
        <h2>Keyboard</h2>
        <dl className="keys">{KEYS.map(([key, what]) => <div key={key}><dt>{key}</dt><dd>{what}</dd></div>)}</dl>
      </section>
    </div>
  );
}
